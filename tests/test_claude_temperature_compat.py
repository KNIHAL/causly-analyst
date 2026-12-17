from agent_core.providers import claude as mod
from agent_core.providers.claude import ClaudeProvider


def _kwargs(flag, monkeypatch):
    monkeypatch.setattr(mod, "_SDK_ACCEPTS_TEMPERATURE", flag)
    p = ClaudeProvider(client=object())
    return p._build_kwargs([], None, None, 100, 0.3)


def test_temperature_sent_when_sdk_supports_it(monkeypatch):
    assert _kwargs(True, monkeypatch)["temperature"] == 0.3


def test_temperature_omitted_when_sdk_dropped_it(monkeypatch):
    assert "temperature" not in _kwargs(False, monkeypatch)
