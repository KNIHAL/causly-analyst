"""Smoke test for the packaged runtime (run after build-sidecar.ps1, before building the installer).

Source-level tests cannot see packaging mistakes: a module PyInstaller did not bundle only
fails inside the exe. This starts the real exe and checks the parts that broke before:
  1. the server comes up,
  2. every model provider can be created (no "No module named ..."),
  3. the execute_code worker runs inside the exe (a DataFrame goes in, a result comes out).

Usage: python smoke_sidecar.py <path to causly-analyst-runtime.exe>
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"


def http(path: str, payload: dict | None = None) -> tuple[int, str]:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def main(exe: str) -> int:
    work = Path(tempfile.mkdtemp(prefix="smoke_"))
    (work / "data").mkdir()
    (work / "data" / "orders.csv").write_text("id,status,amount\n1,paid,10\n2,paid,5\n3,pending,7\n", encoding="utf-8")
    env = dict(os.environ, CAUSLY_APP_DIR=str(work / "app"), CAUSLY_DATA_DIR=str(work / "data"))
    env.pop("CAUSLY_RUNTIME_TOKEN", None)

    failures: list[str] = []
    for name in ("templates/chart_template.html", "vendor/chart.umd.js"):
        if not (Path(exe).parent / "_internal" / "artifacts_visualization" / name).is_file():
            failures.append(f"chart file not packaged: {name}")
    started = time.monotonic()
    proc = subprocess.Popen([exe], env=env, cwd=str(Path(exe).parent), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(240):
            try:
                if http("/health")[0] == 200:
                    break
            except (urllib.error.URLError, ConnectionError, TimeoutError):
                time.sleep(0.5)
        else:
            print("FAIL: runtime did not answer /health within 120 s")
            return 1
        print(f"ok: server up after {time.monotonic() - started:.1f}s")

        for provider in ("groq", "gemini", "claude"):
            status, body = http("/chat", {"provider": provider, "api_key": "smoke-test-key", "message": "hi"})
            if "No module named" in body or "Could not initialize provider" in body:
                failures.append(f"provider {provider}: {body[:200]}")
            else:
                print(f"ok: provider {provider} initialises (HTTP {status})")
    finally:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)

    # The worker mode of the same exe (what execute_code starts for every call).
    req = work / "req.json"
    res = work / "res.json"
    req.write_text(
        json.dumps(
            {
                "code": "import numpy as np\nimport duckdb\nresult = duckdb.sql('select status, count(*) n from orders group by 1 order by 1').df()",
                "data_files": {"orders": str(work / "data" / "orders.csv")},
            }
        ),
        encoding="utf-8",
    )
    started = time.monotonic()
    done = subprocess.run([exe, "--run-worker", str(req), str(res)], capture_output=True, text=True, timeout=120, cwd=str(Path(exe).parent))
    took = time.monotonic() - started
    if not res.exists():
        failures.append(f"worker wrote no result (exit {done.returncode}): {done.stderr[-300:]}")
    else:
        out = json.loads(res.read_text(encoding="utf-8"))
        records = (out.get("table") or {}).get("records")
        if not out.get("success") or records != [{"status": "paid", "n": 2}, {"status": "pending", "n": 1}]:
            failures.append(f"worker gave a wrong result: {str(out)[:300]}")
        else:
            print(f"ok: execute_code worker ran inside the exe in {took:.1f}s")

    for f in failures:
        print("FAIL:", f)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
