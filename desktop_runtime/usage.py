"""A local log of model usage, so the app can show where tokens and time go.

One row per model call: when, which chat and run, provider and model, token counts, seconds.
Only numbers are stored, never questions, answers or data. It lives in its own small SQLite
file in the app data folder, separate from the chats (which the UI keeps), so deleting a chat
does not change what was used.

The log only knows what this app sent to the model. The provider's own console is the
authority on billing and on its rate limits.
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

Period = Literal["today", "month", "all"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS llm_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    run_id TEXT NOT NULL,
    chat_id TEXT,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    seconds REAL NOT NULL DEFAULT 0,
    waited_seconds REAL NOT NULL DEFAULT 0,
    tool_calls INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_llm_calls_ts ON llm_calls (ts);
CREATE INDEX IF NOT EXISTS idx_llm_calls_chat ON llm_calls (chat_id);
"""

_COLUMNS = "ts, run_id, chat_id, provider, model, input_tokens, output_tokens, seconds, waited_seconds, tool_calls"


def _totals(rows: list[sqlite3.Row]) -> dict[str, Any]:
    inp = sum(r["input_tokens"] for r in rows)
    out = sum(r["output_tokens"] for r in rows)
    return {
        "questions": len({r["run_id"] for r in rows}),
        "calls": len(rows),
        "input_tokens": inp,
        "output_tokens": out,
        "total_tokens": inp + out,
        "seconds": round(sum(r["seconds"] for r in rows), 1),
    }


class UsageStore:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    def _connect(self) -> sqlite3.Connection:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self._path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.executescript(_SCHEMA)
        return conn

    def record(
        self,
        *,
        run_id: str,
        chat_id: str | None,
        provider: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        seconds: float,
        waited_seconds: float = 0.0,
        tool_calls: int = 0,
        ts: datetime | None = None,
    ) -> None:
        when = (ts or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
        conn = self._connect()
        try:
            with conn:
                conn.execute(
                    f"INSERT INTO llm_calls ({_COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (when, run_id, chat_id, provider, model, int(input_tokens), int(output_tokens),
                     float(seconds), float(waited_seconds), int(tool_calls)),
                )
        finally:
            conn.close()

    def _rows(self, where: str = "", args: tuple = ()) -> list[sqlite3.Row]:
        if not self._path.exists():
            return []
        conn = self._connect()
        try:
            return conn.execute(f"SELECT {_COLUMNS} FROM llm_calls {where} ORDER BY ts", args).fetchall()
        finally:
            conn.close()

    def chat_total(self, chat_id: str) -> dict[str, Any]:
        """Everything used by one chat (also after the chat itself was deleted in the UI)."""
        return _totals(self._rows("WHERE chat_id = ?", (chat_id,)))

    def summary(self, period: Period = "month", now: datetime | None = None) -> dict[str, Any]:
        """Totals, a per-model split and a per-day split for today, this calendar month, or all time.

        Days and the month boundary are in the computer's local time zone.
        """
        local_now = (now or datetime.now(timezone.utc)).astimezone()
        if period == "today":
            since = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
        elif period == "month":
            since = local_now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        else:
            since = None
        if since is None:
            rows = self._rows()
        else:
            rows = self._rows("WHERE ts >= ?", (since.astimezone(timezone.utc).isoformat(),))

        by_model: dict[tuple[str, str], list[sqlite3.Row]] = defaultdict(list)
        by_day: dict[str, list[sqlite3.Row]] = defaultdict(list)
        for r in rows:
            by_model[(r["provider"], r["model"])].append(r)
            day = datetime.fromisoformat(r["ts"]).astimezone(local_now.tzinfo).date().isoformat()
            by_day[day].append(r)

        models = [
            {"provider": p, "model": m, **_totals(rs)}
            for (p, m), rs in sorted(by_model.items(), key=lambda kv: -sum(r["input_tokens"] + r["output_tokens"] for r in kv[1]))
        ]
        # Every day in the range (zeros included) so a chart has no gaps; capped at the last 31 days.
        if since is not None:
            first = since.date()
        elif by_day:
            first = date.fromisoformat(min(by_day))
        else:
            first = local_now.date()
        first = max(first, local_now.date() - timedelta(days=30))
        days, d = [], first
        while d <= local_now.date():
            rs = by_day.get(d.isoformat(), [])
            t = _totals(rs)
            days.append({"date": d.isoformat(), "questions": t["questions"], "calls": t["calls"],
                         "input_tokens": t["input_tokens"], "output_tokens": t["output_tokens"]})
            d += timedelta(days=1)

        return {
            "period": period,
            "since": since.isoformat() if since else None,
            "totals": _totals(rows),
            "by_model": models,
            "by_day": days,
        }
