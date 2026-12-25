import sys

from execution_backend.local_executor import worker_command


def test_worker_command_from_source():
    cmd = worker_command("req.json", "res.json")
    assert cmd == [sys.executable, "-m", "execution_backend._worker", "req.json", "res.json"]


def test_worker_command_frozen(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    cmd = worker_command("req.json", "res.json")
    assert cmd == [sys.executable, "--run-worker", "req.json", "res.json"]


def test_entry_runs_worker_mode(monkeypatch):
    from desktop_runtime import sidecar_entry
    from execution_backend import _worker

    seen = {}
    monkeypatch.setattr(_worker, "main", lambda: seen.setdefault("argv", list(sys.argv)))
    monkeypatch.setattr(sys, "argv", ["exe", "--run-worker", "a.json", "b.json"])
    sidecar_entry.run()
    assert seen["argv"] == ["exe", "a.json", "b.json"]
