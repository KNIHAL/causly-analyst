import pandas as pd

from agent_core.loop import AgentLoop, FAILURE_NOTE_AFTER
from agent_core.messages import LLMResponse, Role, ToolCallRequest, Usage
from execution_backend import make_execute_code_contract
from execution_backend.base import ExecutionBackend
from execution_backend.contracts import ExecutionResult


class _Backend(ExecutionBackend):
    def __init__(self):
        self.requests = []

    def execute(self, request):
        self.requests.append(request)
        return ExecutionResult(success=True, result=1, stdout="", duration_ms=1)


def _contract(loader=None):
    frames = {"ds_1": pd.DataFrame({"a": [1, 2]})}
    backend = _Backend()
    contract = make_execute_code_contract(
        backend,
        dataset_resolver=lambda ref: frames[ref],
        dataset_registrar=lambda df: "ds_new",
        dataset_loader=loader,
    )
    return contract, backend


def test_dataset_id_still_works():
    contract, backend = _contract()
    out = contract.handler(contract.input_schema(code="result = 1", dataset_id="ds_1"))
    assert out.success
    assert list(backend.requests[0].data_files) == ["df"]


def test_source_entity_is_loaded_in_the_same_call():
    calls = []

    def loader(source, entity):
        calls.append((source, entity))
        return "ds_1"

    contract, backend = _contract(loader)
    out = contract.handler(contract.input_schema(code="result = 1", datasets={"orders": "files/orders_demo.csv"}))
    assert out.success
    assert calls == [("files", "orders_demo.csv")]
    assert list(backend.requests[0].data_files) == ["orders"]


def test_unknown_reference_without_loader_is_an_error():
    contract, _ = _contract()
    out = contract.handler(contract.input_schema(code="result = 1", dataset_id="files/orders"))
    assert not out.success
    assert out.error_type == "DATASET_NOT_FOUND"


def test_unknown_source_entity_is_a_readable_error():
    def loader(source, entity):
        raise ValueError("No such entity")

    contract, _ = _contract(loader)
    out = contract.handler(contract.input_schema(code="result = 1", dataset_id="files/missing"))
    assert not out.success
    assert "No such entity" in out.error_message


class _Provider:
    def __init__(self, n):
        self.n = n
        self.calls = 0

    def complete(self, messages, **kw):
        self.calls += 1
        if self.calls <= self.n:
            return LLMResponse(content="", tool_calls=[ToolCallRequest(id=f"c{self.calls}", name="execute_code", arguments={})],
                               usage=Usage(input_tokens=1, output_tokens=1))
        return LLMResponse(content="done", tool_calls=[], usage=Usage(input_tokens=1, output_tokens=1))


class _FailingExecutor:
    def invoke(self, name, args):
        class R:
            success = False

            class error:
                message = "boom"

        return R


def test_repeated_failures_add_a_do_not_invent_note():
    from agent_core.context import ConversationContext

    loop = AgentLoop(_Provider(FAILURE_NOTE_AFTER + 1), _FailingExecutor(), tools=[])
    ctx = ConversationContext(system="s")
    ctx.add_user("q")
    loop.run(ctx)
    tool_msgs = [m.content for m in ctx.history() if m.role == Role.TOOL]
    assert "Do not estimate" not in tool_msgs[0]
    assert "Do not estimate" in tool_msgs[FAILURE_NOTE_AFTER - 1]
