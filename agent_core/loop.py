"""Core agent loop: plan -> select tool -> execute -> observe -> repeat.

AgentLoop is provider-agnostic (any LLMProvider) and tool-executor-agnostic
(anything shaped like ToolExecutor below) — it does not import tool_gateway.
Hooking a real ToolGateway in is the next task; ToolGateway.invoke already
matches the ToolExecutor.invoke signature structurally, so that hook-up is
expected to be thin glue code, not a new abstraction.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel

from .context import ConversationContext
from .errors import classify_provider_error
from .llm_provider import LLMProvider, LLMProviderError
from .messages import LLMResponse, Message, Role, ToolCallRequest, ToolSpec, Usage

# Provider errors that mean "the model produced an unusable tool call" (e.g.
# Groq's 400 tool_use_failed for malformed JSON arguments). These are worth
# telling the model about and retrying; auth/network/quota errors are not.
_RECOVERABLE_MARKERS = (
    "tool_use_failed", "failed to parse tool call", "invalid tool call",
    "output_parse_failed", "could not be parsed",
)
_RETRY_NOTE = (
    "Your previous reply could not be parsed. Reply again: either a tool call with strictly valid JSON "
    "arguments (keep code short, escape newlines and quotes) or a plain answer."
)


#: After this many tool errors in a row the result carries a "do not invent numbers" reminder.
FAILURE_NOTE_AFTER = 2
_FAILURE_NOTE = (
    "\n[note] Tools have failed several times in a row. Do not estimate or make up numbers. "
    "Either fix the cause of the error or tell the user plainly that the calculation failed and why."
)

#: Name of the built-in tool the model calls to switch on a group of tools.
LOAD_TOOLS = "load_tools"


@dataclass
class ToolGroup:
    """A set of tools kept out of the prompt until the model asks for them.

    Every model call re-sends the definition of every tool it may use, so a long tool list is a
    fixed cost on each step. Only the core tools are sent by default; the model switches on a
    group (for the rest of its run) with the `load_tools` tool, whose own description lists the
    groups and what each is for.
    """

    description: str
    tools: list[ToolSpec] = field(default_factory=list)


class AgentLoopError(Exception):
    """Raised when the loop can't reach a final answer (e.g. max_iterations)."""


class AgentCancelled(AgentLoopError):
    """Raised when a run is stopped on request (`should_cancel` returned True)."""


class TokenBudgetExceeded(AgentLoopError):
    """Raised when a run has used more than `max_total_tokens` and still wants to call tools."""


@runtime_checkable
class ToolExecutor(Protocol):
    """Anything that can execute a tool call by name.

    tool_gateway.ToolGateway.invoke(tool_name, raw_input) matches this
    signature, and its ToolResult (success/data/error) matches the
    structural shape AgentLoop expects back — no adapter needed.
    """

    def invoke(self, tool_name: str, raw_input: dict[str, Any]) -> Any: ...


class AgentLoop:
    def __init__(
        self,
        provider: LLMProvider,
        tool_executor: ToolExecutor,
        tools: list[ToolSpec] | None = None,
        max_iterations: int = 10,
        max_tokens: int = 4096,
        temperature: float = 0.0,
        max_provider_retries: int = 3,
        max_tool_result_chars: int | None = 8000,
        max_total_tokens: int | None = None,
        max_transient_retries: int = 3,
        max_backoff_seconds: float = 30.0,
        sleep: Callable[[float], None] = time.sleep,
        tool_groups: dict[str, ToolGroup] | None = None,
    ) -> None:
        # Cost guards: tool output goes back into the prompt on every later
        # call, so one huge result is paid for repeatedly; and a run that keeps
        # calling tools should be stoppable by budget.
        self._max_tool_result_chars = max_tool_result_chars
        self._max_total_tokens = max_total_tokens
        self._max_transient_retries = max_transient_retries
        self._max_backoff_seconds = max_backoff_seconds
        self._sleep = sleep
        self.usage = Usage()
        self._waited = 0.0  # seconds spent in rate-limit/transient backoff during the current model call
        self._max_provider_retries = max_provider_retries
        self._provider = provider
        self._tool_executor = tool_executor
        self._tools = tools
        self._tool_groups = {n: g for n, g in (tool_groups or {}).items() if g.tools}
        self._active_tools = self._start_tools()
        self._max_iterations = max_iterations
        self._max_tokens = max_tokens
        self._temperature = temperature

    def run(
        self,
        context: ConversationContext,
        *,
        max_iterations: int | None = None,
        should_cancel: Callable[[], bool] | None = None,
        on_event: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> Message:
        """Run the loop until the LLM gives a final answer (no tool_calls).

        Appends every assistant/tool message it produces to `context` as it
        goes, then returns the final assistant Message.
        """
        limit = max_iterations if max_iterations is not None else self._max_iterations

        def check_cancel() -> None:
            # Cooperative stop: checked before every model call and tool call, so a
            # cancelled run starts no further work (a call already in flight finishes).
            if should_cancel is not None and should_cancel():
                raise AgentCancelled("Run was cancelled.")

        def emit(kind: str, data: dict[str, Any]) -> None:
            # Live progress for the caller: token / retry / tool_call / tool_result.
            if on_event is not None:
                on_event(kind, data)

        self.usage = Usage()
        self._active_tools = self._start_tools()
        failures_in_a_row = 0

        for _ in range(limit):
            check_cancel()
            self._waited = 0.0
            started = time.monotonic()
            response = self._complete_with_recovery(context, check_cancel, on_event)
            elapsed = time.monotonic() - started

            response_usage = getattr(response, "usage", None)
            if response_usage is not None:
                self.usage = Usage(
                    input_tokens=self.usage.input_tokens + (response_usage.input_tokens or 0),
                    output_tokens=self.usage.output_tokens + (response_usage.output_tokens or 0),
                )
            # Where the time and tokens of a run go, one event per model call: `seconds` is the
            # whole call including any backoff; `waited_seconds` is the part spent waiting on a
            # rate limit or transient error (the rest is the model itself).
            emit(
                "llm_usage",
                {
                    "seconds": round(elapsed, 2),
                    "waited_seconds": round(self._waited, 2),
                    "input_tokens": getattr(response_usage, "input_tokens", 0) or 0,
                    "output_tokens": getattr(response_usage, "output_tokens", 0) or 0,
                    "tool_calls": len(response.tool_calls or []),
                },
            )

            assistant_msg = context.add_assistant(content=response.content, tool_calls=response.tool_calls)

            if not response.tool_calls:
                return assistant_msg

            used = self.usage.input_tokens + self.usage.output_tokens
            if self._max_total_tokens is not None and used > self._max_total_tokens:
                raise TokenBudgetExceeded(
                    f"Token budget exceeded: used {used} of {self._max_total_tokens} before reaching a final answer."
                )

            for tool_call in response.tool_calls:
                check_cancel()
                emit("tool_call", {"name": tool_call.name, "arguments": tool_call.arguments})
                if tool_call.name == LOAD_TOOLS and self._tool_groups:
                    content = self._load_tools(tool_call.arguments)
                else:
                    result = self._tool_executor.invoke(tool_call.name, tool_call.arguments)
                    content = self._truncate(self._result_to_content(result))
                    failures_in_a_row = failures_in_a_row + 1 if content.startswith("ERROR") else 0
                    if failures_in_a_row >= FAILURE_NOTE_AFTER:
                        content += _FAILURE_NOTE
                context.add_tool_result(tool_call_id=tool_call.id, name=tool_call.name, content=content)
                emit("tool_result", {"name": tool_call.name, "content": content})

        raise AgentLoopError(f"Exceeded max_iterations ({limit}) without a final answer.")

    def _start_tools(self) -> list[ToolSpec] | None:
        """The tools sent on the first model call: the core tools, plus `load_tools` if there are groups."""
        if not self._tool_groups:
            return self._tools
        listing = "; ".join(f"{name}: {g.description}" for name, g in self._tool_groups.items())
        meta = ToolSpec(
            name=LOAD_TOOLS,
            description=(
                "Switch on more tools when the current ones are not enough. Groups - "
                + listing
                + ". Call it once per group; the tools are then available for the rest of this run."
            ),
            parameters={
                "type": "object",
                "properties": {"group": {"type": "string", "enum": list(self._tool_groups)}},
                "required": ["group"],
            },
        )
        return [*(self._tools or []), meta]

    def _load_tools(self, arguments: dict[str, Any]) -> str:
        name = str((arguments or {}).get("group", ""))
        group = self._tool_groups.get(name)
        if group is None:
            return f"ERROR: unknown tool group {name!r}. Available: {', '.join(self._tool_groups)}."
        have = {t.name for t in self._active_tools or []}
        added = [t for t in group.tools if t.name not in have]
        self._active_tools = [*(self._active_tools or []), *added]
        if not added:
            return f"Group {name!r} was already loaded."
        return f"Loaded {name!r}: " + ", ".join(t.name for t in added) + ". You can call them now."

    def _truncate(self, content: str) -> str:
        limit = self._max_tool_result_chars
        if limit is None or len(content) <= limit:
            return content
        omitted = len(content) - limit
        return (
            content[:limit]
            + f"\n[truncated: {omitted} more characters omitted. Aggregate, filter, or select fewer rows/columns "
            "instead of returning raw data.]"
        )

    def _call_provider(
        self,
        context: ConversationContext,
        on_event: Callable[[str, dict[str, Any]], None] | None,
    ) -> LLMResponse:
        kwargs: dict[str, Any] = {
            "tools": self._active_tools,
            "system": context.system,
            "max_tokens": self._max_tokens,
            "temperature": self._temperature,
        }
        if on_event is None:
            return self._provider.complete(context.history(), **kwargs)
        return self._provider.complete_stream(
            context.history(), on_text=lambda text: on_event("token", {"text": text}), **kwargs
        )

    def _complete_with_recovery(
        self,
        context: ConversationContext,
        check_cancel: Callable[[], None] | None = None,
        on_event: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> LLMResponse:
        """Call the provider with bounded recovery.

        - Malformed tool call: tell the model and retry.
        - Rate limit (429) or transient failure (5xx, overload, timeout): back off and
          retry, using the provider's own wait time when it gives one.
        Anything else, or running out of retries, is raised as-is. A "retry" event tells
        listeners to discard any text streamed by the failed attempt.
        """
        parse_retries = 0
        transient_retries = 0
        while True:
            try:
                return self._call_provider(context, on_event)
            except LLMProviderError as e:
                if any(marker in str(e).lower() for marker in _RECOVERABLE_MARKERS):
                    if parse_retries >= self._max_provider_retries:
                        raise
                    parse_retries += 1
                    context.add_user(_RETRY_NOTE)
                    if on_event is not None:
                        on_event("retry", {})
                    continue

                info = classify_provider_error(e)
                if info.kind not in ("rate_limit", "transient") or transient_retries >= self._max_transient_retries:
                    raise
                delay = (
                    info.retry_after
                    if info.retry_after is not None
                    else min(2.0**transient_retries, self._max_backoff_seconds)
                )
                if delay > self._max_backoff_seconds:
                    raise  # asked to wait too long; surface it (the message says how long)
                transient_retries += 1
                if on_event is not None:
                    on_event("retry", {})
                self._wait(delay, check_cancel)

    def _wait(self, seconds: float, check_cancel: Callable[[], None] | None) -> None:
        """Sleep in short slices so a Stop request is noticed during a backoff."""
        remaining = seconds
        self._waited += seconds
        while remaining > 0:
            step = min(0.25, remaining)
            self._sleep(step)
            remaining -= step
            if check_cancel is not None:
                check_cancel()

    @staticmethod
    def _result_to_content(result: Any) -> str:
        """Turn a ToolExecutor result into the string a TOOL message carries.

        Duck-typed against tool_gateway.ToolResult's shape (success/data/error)
        without importing it, per the module boundary described above.
        """
        success = getattr(result, "success", None)

        if success is False:
            error = getattr(result, "error", None)
            message = getattr(error, "message", None) or str(error) if error is not None else "Unknown error"
            return f"ERROR: {message}"

        data = getattr(result, "data", result)
        return AgentLoop._stringify(data)

    @staticmethod
    def _stringify(data: Any) -> str:
        if data is None:
            return ""
        if isinstance(data, str):
            return data
        if isinstance(data, BaseModel):
            return data.model_dump_json()
        if isinstance(data, (dict, list)):
            return json.dumps(data)
        return str(data)
