"""The local usage log: storing model calls, totals per chat / model / day, and the /usage endpoints."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from agent_core.llm_provider import LLMProvider
from agent_core.messages import LLMResponse, Usage
from desktop_runtime import main as runtime
from desktop_runtime.usage import UsageStore

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


def rec(store, *, run="r1", chat="c1", model="m1", inp=100, out=10, secs=1.0, ts=NOW, provider="groq"):
    store.record(run_id=run, chat_id=chat, provider=provider, model=model, input_tokens=inp,
                 output_tokens=out, seconds=secs, ts=ts)


@pytest.fixture()
def store(tmp_path):
    return UsageStore(tmp_path / "usage.db")


def test_empty_store_reports_zeros_and_creates_no_file(tmp_path):
    s = UsageStore(tmp_path / "usage.db")
    out = s.summary("month", now=NOW)
    assert out["totals"]["total_tokens"] == 0 and out["by_model"] == []
    assert s.chat_total("x")["calls"] == 0
    assert not (tmp_path / "usage.db").exists()  # only reading never creates the database


def test_chat_total_sums_calls_and_counts_questions(store):
    rec(store, run="a", inp=100, out=10)
    rec(store, run="a", inp=200, out=20)  # same question, second model call
    rec(store, run="b", inp=50, out=5)
    rec(store, chat="other", inp=999, out=1)
    t = store.chat_total("c1")
    assert (t["questions"], t["calls"], t["input_tokens"], t["output_tokens"], t["total_tokens"]) == (2, 3, 350, 35, 385)


def test_summary_periods_split_today_month_and_all(store):
    rec(store, ts=NOW)
    rec(store, ts=NOW - timedelta(days=3))
    rec(store, ts=NOW - timedelta(days=60))
    tz = NOW.astimezone().tzinfo
    today = store.summary("today", now=NOW)["totals"]["calls"]
    month = store.summary("month", now=NOW)["totals"]["calls"]
    allt = store.summary("all", now=NOW)["totals"]["calls"]
    assert today == 1 and allt == 3 and 1 <= month <= 2
    assert tz is not None


def test_by_model_is_sorted_by_tokens_and_by_day_has_no_gaps(store):
    rec(store, model="small", inp=10, out=1)
    rec(store, model="big", inp=5000, out=500)
    out = store.summary("all", now=NOW)
    assert [m["model"] for m in out["by_model"]] == ["big", "small"]
    days = [d["date"] for d in out["by_day"]]
    assert days == sorted(days) and len(days) == len(set(days))
    assert sum(d["input_tokens"] for d in out["by_day"]) == 5010


def test_only_numbers_are_stored(store):
    rec(store)
    import sqlite3

    cols = [r[1] for r in sqlite3.connect(store._path).execute("PRAGMA table_info(llm_calls)")]
    assert not {"content", "message", "question", "answer", "prompt", "api_key"} & set(cols)


# -- /usage endpoints and /chat logging ---------------------------------------


class OneShot(LLMProvider):
    _model = "test-model"

    def complete(self, messages, tools=None, **kw):
        return LLMResponse(content="hi", usage=Usage(input_tokens=321, output_tokens=12))

    def complete_stream(self, messages, tools=None, *, on_text, **kw):
        on_text("hi")
        return self.complete(messages, tools)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, "USAGE", UsageStore(tmp_path / "usage.db"))
    monkeypatch.setattr(runtime, "_make_provider", lambda req: OneShot())
    monkeypatch.setattr(runtime, "_resolve_provider_choice", lambda req: ("groq", "k", "test-model"))
    return TestClient(runtime.app)


def test_chat_logs_one_row_per_model_call_with_its_chat_id(client):
    resp = client.post("/chat", json={"message": "hello", "chat_id": "chat-1"})
    assert resp.status_code == 200
    total = client.get("/usage/chats/chat-1").json()
    assert (total["questions"], total["calls"], total["input_tokens"], total["output_tokens"]) == (1, 1, 321, 12)
    assert client.get("/usage/chats/other").json()["calls"] == 0


def test_usage_summary_endpoint_lists_the_model(client):
    client.post("/chat", json={"message": "hello", "chat_id": "chat-1"})
    body = client.get("/usage", params={"period": "all"}).json()
    assert body["totals"]["total_tokens"] == 333
    assert body["by_model"][0]["model"] == "test-model" and body["by_model"][0]["provider"] == "groq"
    assert client.get("/usage", params={"period": "nonsense"}).status_code == 422


def test_a_failing_usage_log_never_breaks_the_chat(client, monkeypatch):
    def boom(**kw):
        raise OSError("disk full")

    monkeypatch.setattr(runtime.USAGE, "record", boom)
    resp = client.post("/chat", json={"message": "hello"})
    assert resp.status_code == 200 and '"final"' in resp.text.replace("event: final", '"final"')


def test_chat_id_is_optional_and_length_limited(client):
    assert client.post("/chat", json={"message": "hi"}).status_code == 200
    assert client.post("/chat", json={"message": "hi", "chat_id": "x" * 65}).status_code == 422
