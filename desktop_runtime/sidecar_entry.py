"""Entry point of the packaged runtime (PyInstaller).

In the frozen exe ``sys.executable`` is the runtime itself, not a Python
interpreter, so the ``execute_code`` worker cannot be started with ``-m``.
LocalExecutor starts ``<exe> --run-worker <request.json> <result.json>``
instead, and this entry runs the worker *before* the server is imported
(importing ``desktop_runtime.main`` starts the whole runtime).
"""

from __future__ import annotations

import sys

WORKER_FLAG = "--run-worker"


def run() -> None:
    if len(sys.argv) >= 4 and sys.argv[1] == WORKER_FLAG:
        from execution_backend import _worker

        sys.argv = [sys.argv[0], sys.argv[2], sys.argv[3]]
        _worker.main()
        return

    from desktop_runtime.main import main

    main()


if __name__ == "__main__":
    run()
