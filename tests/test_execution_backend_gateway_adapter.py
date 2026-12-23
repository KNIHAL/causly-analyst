"""Tests for execution_backend.gateway_adapter — wiring LocalExecutor into
a real ToolGateway via the execute_code ToolContract."""

from execution_backend.gateway_adapter import make_execute_code_contract
from execution_backend.local_executor import LocalExecutor
from tool_gateway.contracts import Permission
from tool_gateway.gateway import ToolGateway


def new_gateway_with_execute_code(**contract_kwargs) -> ToolGateway:
    gw = ToolGateway(granted_permissions={Permission.EXECUTE_CODE})
    gw.register(make_execute_code_contract(LocalExecutor(), **contract_kwargs))
    return gw


def test_execute_code_tool_runs_through_gateway():
    gw = new_gateway_with_execute_code()
    result = gw.invoke("execute_code", {"code": "result = 2 + 2"})
    assert result.success
    assert result.data.success
    assert result.data.result == 4


def test_execute_code_tool_reports_security_violation_via_gateway():
    gw = new_gateway_with_execute_code()
    result = gw.invoke("execute_code", {"code": "import os\nresult = 1"})
    assert result.success  # gateway call itself succeeded
    assert not result.data.success
    assert result.data.error_type == "SECURITY_VIOLATION"


def test_execute_code_denied_without_permission():
    gw = ToolGateway(granted_permissions=set())
    gw.register(make_execute_code_contract(LocalExecutor()))
    result = gw.invoke("execute_code", {"code": "result = 1"})
    assert not result.success
    assert result.error.type == "PERMISSION_DENIED"


def _frames(frames):
    import pandas as pd

    def resolver(dataset_id):
        return pd.DataFrame(frames[dataset_id])

    return resolver


def test_datasets_dict_is_available_in_code():
    gw = new_gateway_with_execute_code(dataset_resolver=_frames({"a": {"x": [1, 2]}, "b": {"x": [10]}}))
    out = gw.invoke("execute_code", {
        "code": "result = int(datasets['orders']['x'].sum() + datasets['items']['x'].sum())",
        "datasets": {"orders": "a", "items": "b"},
    })
    assert out.data.success, out.data.error_message
    assert out.data.result == 13


def test_name_error_lists_loaded_variables():
    gw = new_gateway_with_execute_code(dataset_resolver=_frames({"a": {"x": [1]}}))
    out = gw.invoke("execute_code", {"code": "result = df_abc123", "dataset_id": "a"})
    assert not out.data.success
    assert "Loaded dataset variables: df" in out.data.error_message


def test_name_error_without_datasets_says_to_pass_one():
    gw = new_gateway_with_execute_code()
    out = gw.invoke("execute_code", {"code": "result = df.shape"})
    assert "pass dataset_id" in out.data.error_message


def test_datasets_is_a_reserved_variable_name():
    gw = new_gateway_with_execute_code(dataset_resolver=_frames({"a": {"x": [1]}}))
    out = gw.invoke("execute_code", {"code": "result = 1", "datasets": {"datasets": "a"}})
    assert out.data.error_type == "INVALID_INPUT"
