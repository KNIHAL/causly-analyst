"""Talks to the Causly Analyst runtime exactly like the desktop UI does: POST /chat, read SSE."""
from __future__ import annotations

import json
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

import requests


@dataclass
class ChatResult:
    answer: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    tool_results: list[dict[str, Any]] = field(default_factory=list)
    error: dict[str, Any] | None = None
    retries: int = 0
    seconds: float = 0.0


def parse_sse(lines: Iterable[str]) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield (event, data) pairs from the lines of a text/event-stream response."""
    event, data_lines = "message", []
    for raw in lines:
        line = raw.rstrip("\r\n")
        if line == "":
            if data_lines:
                try:
                    payload = json.loads("\n".join(data_lines))
                except json.JSONDecodeError:
                    payload = {}
                yield event, payload if isinstance(payload, dict) else {}
            event, data_lines = "message", []
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
    if data_lines:
        try:
            payload = json.loads("\n".join(data_lines))
        except json.JSONDecodeError:
            payload = {}
        yield event, payload if isinstance(payload, dict) else {}


def collect(events: Iterable[tuple[str, dict[str, Any]]]) -> ChatResult:
    """Fold a stream of runtime events into one result."""
    result = ChatResult()
    streamed: list[str] = []
    final: str | None = None
    for kind, data in events:
        if kind == "token":
            streamed.append(str(data.get("text", "")))
        elif kind == "retry":
            streamed.clear()
            result.retries += 1
        elif kind == "tool_call":
            result.tool_calls.append(data)
        elif kind == "tool_result":
            result.tool_results.append(data)
        elif kind == "final":
            final = str(data.get("content") or "")
        elif kind == "error":
            result.error = data
    result.answer = final if final is not None else "".join(streamed)
    return result


def chat(base_url: str, payload: dict[str, Any], token: str | None = None, timeout: float = 600) -> ChatResult:
    """One question, one fresh conversation. Never raises for model/runtime errors: they are in .error."""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    started = time.monotonic()
    try:
        with requests.post(
            f"{base_url}/chat", json=payload, headers=headers, stream=True, timeout=timeout
        ) as response:
            if response.status_code != 200:
                result = ChatResult(error={"message": response.text[:500], "code": f"http_{response.status_code}"})
            else:
                response.encoding = "utf-8"
                result = collect(parse_sse(response.iter_lines(decode_unicode=True)))
    except requests.RequestException as exc:
        result = ChatResult(error={"message": str(exc)[:500], "code": "connection"})
    result.seconds = time.monotonic() - started
    return result
