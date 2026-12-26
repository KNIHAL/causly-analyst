"""A chat with an id keeps running without its page, can be replayed and can be stopped."""
from __future__ import annotations

import time

from fastapi.testclient import TestClient

from agent_core.messages import LLMResponse
from desktop_runtime import main
from tests.test_chat_cancel import FakeProvider, fake_runtime, parse_sse  # noqa: F401


def test_run_can_be_replayed(fake_runtime):  # noqa: F811
    fake_runtime(FakeProvider([LLMResponse(content="all done")]))
    client = TestClient(main.app)

    first = client.post("/chat", json={"message": "total?", "chat_id": "c-replay"})
    again = client.get("/chat/runs/c-replay")

    assert parse_sse(again.text) == parse_sse(first.text)
    assert parse_sse(again.text)[-1] == ("final", {"content": "all done"})


def test_unknown_run_is_404():
    assert TestClient(main.app).get("/chat/runs/nope").status_code == 404


def test_cancel_stops_the_run(fake_runtime):  # noqa: F811
    provider = fake_runtime(FakeProvider(delay=0.1, endless_tool_calls=True))
    run = main._Run()
    main._keep_run("c-stop", run)

    assert TestClient(main.app).post("/chat/runs/c-stop/cancel").status_code == 204
    assert run.cancel.is_set()
    time.sleep(0.1)
    assert provider.calls == 0
