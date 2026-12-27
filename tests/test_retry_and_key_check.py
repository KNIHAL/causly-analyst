import httpx
import pytest
from fastapi.testclient import TestClient

from agent_core.llm_provider import LLMProviderError
from agent_core.loop import _RECOVERABLE_MARKERS
from desktop_runtime import main


def test_groq_parse_failure_is_retryable():
    error = str(LLMProviderError("Groq call failed: Parsing failed. The model generated output that could not be parsed."))
    assert any(marker in error.lower() for marker in _RECOVERABLE_MARKERS)


@pytest.mark.parametrize("status, expected", [(401, 400), (200, 204), (503, 204)])
def test_key_check(monkeypatch, status, expected):
    monkeypatch.setattr(main.httpx, "get", lambda *a, **k: httpx.Response(status))
    body = {"provider_name": "groq", "api_key": "x"}
    assert TestClient(main.app).post("/settings/providers/check", json=body).status_code == expected
