"""Start a private copy of the runtime for a benchmark run.

It gets its own app folder (settings, databases) and its own port, and reads the benchmark
data folder, so a run never touches the user's real Causly Analyst settings or data.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import requests

REPO_ROOT = Path(__file__).resolve().parent.parent


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@contextmanager
def spawn_runtime(data_dir: Path | str, startup_timeout: float = 90) -> Iterator[str]:
    """Yield the base URL of a fresh runtime; stop it afterwards."""
    port = free_port()
    workdir = Path(tempfile.mkdtemp(prefix="pandasbench_"))
    log_path = workdir / "runtime.log"
    env = dict(os.environ)
    env.update(
        CAUSLY_APP_DIR=str(workdir / "app"),
        CAUSLY_DATA_DIR=str(Path(data_dir).resolve()),
        PYTHONIOENCODING="utf-8",
    )
    env.pop("CAUSLY_RUNTIME_TOKEN", None)
    code = f"import uvicorn; uvicorn.run('desktop_runtime.main:app', host='127.0.0.1', port={port}, log_level='warning')"
    with open(log_path, "w", encoding="utf-8") as log:
        proc = subprocess.Popen(
            [sys.executable, "-c", code], cwd=REPO_ROOT, env=env, stdout=log, stderr=subprocess.STDOUT
        )
    base_url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + startup_timeout
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            try:
                if requests.get(f"{base_url}/health", timeout=2).status_code == 200:
                    yield base_url
                    return
            except requests.RequestException:
                time.sleep(0.5)
        tail = log_path.read_text(encoding="utf-8", errors="replace")[-1500:]
        raise RuntimeError(f"runtime did not start within {startup_timeout:.0f}s. Log tail:\n{tail}")
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
