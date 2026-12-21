"""Tool groups: the loop sends only core tools until the model loads a group, and the
runtime's grouping covers exactly the tools that are registered."""
from __future__ import annotations

import json
from types import SimpleNamespace

from agent_core import AgentLoop, ConversationContext
from agent_core.llm_provider import LLMProvider
from agent_core.loop import LOAD_TOOLS, ToolGroup
from agent_core.messages import LLMResponse, ToolCallRequest, ToolSpec
from desktop_runtime import tool_groups
from desktop_runtime.main import GATEWAY


def spec(name: str) -> ToolSpec:
    return ToolSpec(name=name, description=f"{name} tool", parameters={"type": "object", "properties": {}})


def call(name: str, **args) -> LLMResponse:
    return LLMResponse(
        tool_calls=[ToolCallRequest(id=f"id-{name}", name=name, arguments=args)], stop_reason="tool_use"
    )


class RecordingProvider(LLMProvider):
    """Plays back scripted responses and records which tools each model call was offered."""

    def __init__(self, responses: list[LLMResponse]) -> None:
        self._responses = list(responses)
        self.offered: list[list[str]] = []

    def complete(self, messages, tools=None, *, system=None, max_tokens=4096, temperature=0.0):
        self.offered.append([t.name for t in tools or []])
        return self._responses.pop(0)


class Executor:
    def __init__(self) -> None:
        self.invoked: list[str] = []

    def invoke(self, name, arguments):
        self.invoked.append(name)
        return SimpleNamespace(success=True, data="ok")


def run(provider, groups, executor=None):
    loop = AgentLoop(
        provider=provider,
        tool_executor=executor or Executor(),
        tools=[spec("core_a"), spec("core_b")],
        tool_groups=groups,
    )
    ctx = ConversationContext(system="s")
    ctx.add_user("q")
    return loop.run(ctx), ctx


GROUPS = {
    "extras": ToolGroup(description="more stuff", tools=[spec("x1"), spec("x2")]),
    "other": ToolGroup(description="other stuff", tools=[spec("o1")]),
}


def test_only_core_tools_and_load_tools_are_offered_at_first():
    provider = RecordingProvider([LLMResponse(content="done")])
    run(provider, GROUPS)
    assert provider.offered == [["core_a", "core_b", LOAD_TOOLS]]


def test_load_tools_description_lists_the_groups():
    captured = []

    class P(RecordingProvider):
        def complete(self, messages, tools=None, **kw):
            captured.extend(tools or [])
            return super().complete(messages, tools, **kw)

    run(P([LLMResponse(content="done")]), GROUPS)
    meta = next(t for t in captured if t.name == LOAD_TOOLS)
    assert "extras: more stuff" in meta.description and "other: other stuff" in meta.description
    assert meta.parameters["properties"]["group"]["enum"] == ["extras", "other"]


def test_loading_a_group_makes_its_tools_available_from_the_next_call():
    executor = Executor()
    provider = RecordingProvider([call(LOAD_TOOLS, group="extras"), call("x1"), LLMResponse(content="done")])
    run(provider, GROUPS, executor)
    assert provider.offered[1] == ["core_a", "core_b", LOAD_TOOLS, "x1", "x2"]
    assert provider.offered[2] == provider.offered[1]
    assert "other" not in " ".join(provider.offered[2]) and "o1" not in provider.offered[2]
    # load_tools is handled by the loop itself, never sent to the tool executor
    assert executor.invoked == ["x1"]


def test_load_tools_result_names_the_tools_and_is_idempotent():
    provider = RecordingProvider(
        [call(LOAD_TOOLS, group="extras"), call(LOAD_TOOLS, group="extras"), LLMResponse(content="done")]
    )
    _, ctx = run(provider, GROUPS)
    results = [m.content for m in ctx.messages if m.role.value == "tool"]
    assert results[0].startswith("Loaded 'extras': x1, x2")
    assert "already loaded" in results[1]
    assert provider.offered[2].count("x1") == 1


def test_unknown_group_is_an_error_the_model_can_read():
    provider = RecordingProvider([call(LOAD_TOOLS, group="nope"), LLMResponse(content="done")])
    _, ctx = run(provider, GROUPS)
    result = next(m.content for m in ctx.messages if m.role.value == "tool")
    assert result.startswith("ERROR: unknown tool group") and "extras" in result


def test_each_run_starts_again_from_the_core_tools():
    provider = RecordingProvider([call(LOAD_TOOLS, group="extras"), LLMResponse(content="a"), LLMResponse(content="b")])
    loop = AgentLoop(provider=provider, tool_executor=Executor(), tools=[spec("core_a")], tool_groups=GROUPS)
    for _ in range(2):
        ctx = ConversationContext(system="s")
        ctx.add_user("q")
        loop.run(ctx)
    assert provider.offered[0] == ["core_a", LOAD_TOOLS]
    assert provider.offered[-1] == ["core_a", LOAD_TOOLS]


def test_without_groups_tools_are_sent_unchanged_and_load_tools_is_not_added():
    provider = RecordingProvider([LLMResponse(content="done")])
    run(provider, None)
    assert provider.offered == [["core_a", "core_b"]]


# -- the runtime's grouping ---------------------------------------------------


def _registered() -> set[str]:
    from agent_core import tool_specs_from_gateway

    return {s.name for s in tool_specs_from_gateway(GATEWAY)}


def test_every_grouped_name_is_a_registered_tool():
    grouped = {n for _, names in tool_groups.GROUPS.values() for n in names}
    assert grouped <= _registered(), f"typo or removed tool: {sorted(grouped - _registered())}"


def test_no_tool_is_in_two_groups():
    names = [n for _, ns in tool_groups.GROUPS.values() for n in ns]
    assert len(names) == len(set(names))


def test_split_keeps_the_everyday_tools_core_and_groups_the_rest(monkeypatch):
    from agent_core import tool_specs_from_gateway

    monkeypatch.delenv(tool_groups.ENV_ALL_TOOLS, raising=False)
    core, groups = tool_groups.split_tools(tool_specs_from_gateway(GATEWAY))
    core_names = {s.name for s in core}
    assert {"fetch_dataset", "execute_code", "query_data", "profile_dataset"} <= core_names
    assert "generate_chart" in {t.name for t in groups["charts_reports"].tools}
    # nothing is lost: core + groups is every registered tool, each exactly once
    all_names = core_names | {t.name for g in groups.values() for t in g.tools}
    assert all_names == _registered()
    assert len(core) + sum(len(g.tools) for g in groups.values()) == len(_registered())


def test_core_tool_definitions_are_much_smaller_than_all_of_them(monkeypatch):
    from agent_core import tool_specs_from_gateway

    monkeypatch.delenv(tool_groups.ENV_ALL_TOOLS, raising=False)
    specs = tool_specs_from_gateway(GATEWAY)
    size = lambda ss: sum(len(json.dumps([s.name, s.description, s.parameters])) for s in ss)
    core, _ = tool_groups.split_tools(specs)
    assert size(core) < size(specs) * 0.3


def test_env_switch_sends_every_tool(monkeypatch):
    from agent_core import tool_specs_from_gateway

    monkeypatch.setenv(tool_groups.ENV_ALL_TOOLS, "1")
    specs = tool_specs_from_gateway(GATEWAY)
    core, groups = tool_groups.split_tools(specs)
    assert len(core) == len(specs) and groups == {}
