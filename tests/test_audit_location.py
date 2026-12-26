from pathlib import Path

from desktop_runtime import main as runtime


def test_audit_log_is_not_written_into_the_working_directory(tmp_path, monkeypatch):
    # The packaged app runs with the install folder as working directory.
    monkeypatch.chdir(tmp_path)
    runtime.build_runtime()
    assert not (Path(tmp_path) / "tool_gateway").exists()
