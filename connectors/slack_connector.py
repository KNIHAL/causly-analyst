"""Slack connector -- REST API (slack.com/api), auth via a bot token.
A channel is an entity; fetch() returns its messages via conversations.history.

Columns: ts, datetime (UTC, from ts), user (id), user_name, text, type,
subtype, thread_ts, reply_count. Thread replies themselves are not
included (Slack returns them from a different endpoint); `reply_count`
shows which messages started a thread.

Verified against a live Slack workspace (25 messages in a channel, a
channel the bot is not in, bad token) and against a mocked HTTP layer --
see tests/test_connectors_slack.py. Found by testing live: `user` was only
an id and `ts` a raw epoch string, which makes "who" and "when" questions
impossible, so `user_name` and `datetime` were added. Only channels the bot
has joined are listed, because the others cannot be read.

`user_name` needs the `users:read` scope; without it the column is empty
rather than the fetch failing.
"""

from __future__ import annotations

import time

import pandas as pd
import requests

from .base import Connector
from .errors import EntityNotFoundError

_BASE_URL = "https://slack.com/api"
_RAW_FIELDS = ["ts", "user", "text", "type", "subtype", "thread_ts", "reply_count"]
_COLUMNS = ["ts", "datetime", "user", "user_name", "text", "type", "subtype", "thread_ts", "reply_count"]
_FIELD_TYPES = {
    "ts": "string", "datetime": "datetime", "user": "string", "user_name": "string", "text": "string",
    "type": "string", "subtype": "string", "thread_ts": "string", "reply_count": "number",
}
_MAX_RATE_LIMIT_WAIT = 30  # seconds to honour a Retry-After header


class SlackConnector(Connector):
    name = "slack"

    def __init__(self, bot_token: str) -> None:
        self._headers = {"Authorization": f"Bearer {bot_token}"}

    def _get(self, method: str, params: dict) -> dict:
        """GET a Slack method, waiting out HTTP 429 rate limits (Retry-After) a few times."""
        for attempt in range(4):
            resp = requests.get(f"{_BASE_URL}/{method}", headers=self._headers, params=params, timeout=10)
            if resp.status_code == 429 and attempt < 3:
                try:
                    wait = float(resp.headers.get("Retry-After", 1))
                except (TypeError, ValueError):
                    wait = 1.0
                time.sleep(min(max(wait, 1.0), _MAX_RATE_LIMIT_WAIT))
                continue
            return resp.json()
        return {"ok": False, "error": "ratelimited"}

    def test_connection(self) -> bool:
        try:
            resp = requests.post(f"{_BASE_URL}/auth.test", headers=self._headers, timeout=10)
            return bool(resp.json().get("ok"))
        except Exception:
            return False

    def _channels(self) -> list[dict]:
        channels: list[dict] = []
        params: dict = {"limit": 200}
        while True:
            data = self._get("conversations.list", params)
            if not data.get("ok"):
                raise EntityNotFoundError(f"Slack API error listing channels: {data.get('error')}")
            channels.extend(data.get("channels", []))
            cursor = data.get("response_metadata", {}).get("next_cursor")
            if not cursor:
                return channels
            params["cursor"] = cursor

    def list_entities(self) -> list[str]:
        # Channels the bot has not joined cannot be read, so they are not offered.
        return sorted(c["name"] for c in self._channels() if c.get("is_member", True))

    def _resolve_channel_id(self, entity: str) -> str:
        # Slack channel IDs look like "C0123ABCDEF" -- accept as-is if so shaped.
        if entity[:1] in ("C", "G", "D") and entity[1:].isalnum() and entity.isupper():
            return entity
        wanted = entity.lstrip("#")
        for c in self._channels():
            if c["name"] == wanted:
                return c["id"]
        raise EntityNotFoundError(f"No Slack channel named '{entity}'.")

    def get_schema(self, entity: str) -> dict:
        self._resolve_channel_id(entity)  # validates existence
        return {"fields": list(_COLUMNS), "field_types": dict(_FIELD_TYPES)}

    def _user_names(self) -> dict[str, str]:
        """{user id: best display name}. Empty if the token cannot list users."""
        names: dict[str, str] = {}
        try:
            params: dict = {"limit": 200}
            while True:
                data = self._get("users.list", params)
                if not data.get("ok"):
                    return names
                for u in data.get("members", []):
                    profile = u.get("profile") or {}
                    names[u["id"]] = profile.get("display_name") or u.get("real_name") or u.get("name") or u["id"]
                cursor = data.get("response_metadata", {}).get("next_cursor")
                if not cursor:
                    return names
                params["cursor"] = cursor
        except Exception:  # noqa: BLE001 - names are a nicety; never fail the fetch over them
            return names

    def fetch(
        self,
        entity: str,
        *,
        columns: list[str] | None = None,
        limit: int | None = None,
        filters: dict | None = None,
    ) -> pd.DataFrame:
        channel_id = self._resolve_channel_id(entity)
        rows: list[dict] = []
        params: dict = {"channel": channel_id, "limit": min(limit, 200) if limit else 200}
        while True:
            data = self._get("conversations.history", params)
            if not data.get("ok"):
                if data.get("error") == "not_in_channel":
                    raise EntityNotFoundError(
                        f"The bot is not a member of '{entity}'. Invite it there (/invite @<bot name>) and try again."
                    )
                raise EntityNotFoundError(f"Slack API error fetching '{entity}': {data.get('error')}")
            for m in data.get("messages", []):
                rows.append({f: m.get(f) for f in _RAW_FIELDS})
            if not data.get("has_more"):
                break
            params["cursor"] = data.get("response_metadata", {}).get("next_cursor")
            if limit is not None and len(rows) >= limit:
                break

        df = pd.DataFrame(rows, columns=_RAW_FIELDS)
        df["datetime"] = pd.to_datetime(pd.to_numeric(df["ts"], errors="coerce"), unit="s", utc=True)
        names = self._user_names() if df["user"].notna().any() else {}
        df["user_name"] = df["user"].map(names)
        df = df[_COLUMNS]
        if filters:
            for col, val in filters.items():
                df = df[df[col] == val]
        if limit is not None:
            df = df.head(limit)
        if columns:
            df = df[columns]
        return df.reset_index(drop=True)
