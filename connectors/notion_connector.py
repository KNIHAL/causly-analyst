"""Notion connector -- REST API (api.notion.com), auth via an integration
token. A Notion "database" (in the structured-table sense) is an entity;
its pages are rows, its properties are columns. Entities are addressed by
database ID (title isn't guaranteed unique).

Verified against a live Notion workspace (40-row and 105-row databases,
an empty one, bad token) and against a mocked HTTP layer -- see
tests/test_connectors_notion.py.

Entities are listed by database *title* (what the user and the model both
know), with a short id suffix only when two databases share a title. The
full database id is accepted everywhere too. Found by testing live: with
bare UUIDs the agent could not tell "Sales Demo" from other databases and
fetched them all.
"""

from __future__ import annotations

import re

import pandas as pd
import requests

from .base import Connector
from .errors import EntityNotFoundError

_NOTION_VERSION = "2022-06-28"
_BASE_URL = "https://api.notion.com/v1"
_ID_RE = re.compile(r"^[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}$")


def _extract_value(prop: dict):
    ptype = prop.get("type")
    value = prop.get(ptype)
    if ptype in ("title", "rich_text"):
        return "".join(t.get("plain_text", "") for t in value) if value else None
    if ptype in ("number", "url", "email", "phone_number", "checkbox", "created_time", "last_edited_time"):
        return value
    if ptype in ("select", "status"):
        return value["name"] if value else None
    if ptype == "multi_select":
        return [v["name"] for v in value] if value else []
    if ptype == "date":
        return value.get("start") if value else None
    if ptype == "people":
        return [p.get("name") for p in value] if value else []
    if ptype == "relation":
        return [r["id"] for r in value] if value else []
    if ptype in ("formula", "rollup"):
        inner = value or {}
        return inner.get(inner.get("type"))
    return value


def _build_filter(props_meta: dict, filters: dict) -> dict:
    conditions = []
    for col, val in filters.items():
        ptype = props_meta.get(col, {}).get("type", "rich_text")
        if ptype == "title":
            cond = {"property": col, "title": {"equals": val}}
        elif ptype == "number":
            cond = {"property": col, "number": {"equals": val}}
        elif ptype in ("select", "status"):
            cond = {"property": col, ptype: {"equals": val}}
        elif ptype == "checkbox":
            cond = {"property": col, "checkbox": {"equals": val}}
        elif ptype == "date":
            cond = {"property": col, "date": {"equals": val}}
        else:
            cond = {"property": col, "rich_text": {"equals": val}}
        conditions.append(cond)
    return conditions[0] if len(conditions) == 1 else {"and": conditions}


class NotionConnector(Connector):
    name = "notion"

    def __init__(self, api_token: str) -> None:
        self._headers = {
            "Authorization": f"Bearer {api_token}",
            "Notion-Version": _NOTION_VERSION,
            "Content-Type": "application/json",
        }
        self._names: dict[str, str] = {}  # display name -> database id

    def test_connection(self) -> bool:
        try:
            resp = requests.get(f"{_BASE_URL}/users/me", headers=self._headers, timeout=10)
            return resp.status_code == 200
        except Exception:
            return False

    def list_entities(self) -> list[str]:
        found: list[tuple[str, str]] = []  # (id, title)
        body: dict = {"filter": {"property": "object", "value": "database"}, "page_size": 100}
        while True:
            resp = requests.post(f"{_BASE_URL}/search", headers=self._headers, json=body, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            for r in data.get("results", []):
                title = "".join(t.get("plain_text", "") for t in r.get("title") or []).strip()
                found.append((r["id"], title))
            if not data.get("has_more"):
                break
            body["start_cursor"] = data["next_cursor"]

        counts: dict[str, int] = {}
        for _, title in found:
            counts[title.lower()] = counts.get(title.lower(), 0) + 1
        names: dict[str, str] = {}
        for db_id, title in found:
            if not title:
                name = db_id  # untitled: the id is all there is
            elif counts[title.lower()] > 1:
                name = f"{title} ({db_id.replace('-', '')[:8]})"
            else:
                name = title
            names[name] = db_id
        self._names = names
        return sorted(names)

    def _resolve(self, entity: str) -> str:
        """A display name (any case) or a database id -> the database id."""
        if _ID_RE.match(entity):
            return entity  # already an id: no lookup needed

        def lookup() -> str | None:
            if entity in self._names:
                return self._names[entity]
            for name, db_id in self._names.items():
                if name.lower() == entity.strip().lower():
                    return db_id
            return None

        found = lookup()
        if found is None:
            self.list_entities()  # not seen yet (or a database was added): refresh once
            found = lookup()
        return found or entity

    def _get_database(self, entity: str) -> dict:
        entity = self._resolve(entity)
        resp = requests.get(f"{_BASE_URL}/databases/{entity}", headers=self._headers, timeout=10)
        if resp.status_code == 404:
            raise EntityNotFoundError(f"No Notion database '{entity}'.")
        resp.raise_for_status()
        return resp.json()

    def get_schema(self, entity: str) -> dict:
        props = self._get_database(entity).get("properties", {})
        return {
            "fields": list(props.keys()),
            "field_types": {name: meta.get("type", "unknown") for name, meta in props.items()},
        }

    def fetch(
        self,
        entity: str,
        *,
        columns: list[str] | None = None,
        limit: int | None = None,
        filters: dict | None = None,
    ):
        entity = self._resolve(entity)
        props_meta = self._get_database(entity).get("properties", {})
        body: dict = {"page_size": min(limit, 100) if limit else 100}
        if filters:
            body["filter"] = _build_filter(props_meta, filters)

        rows: list[dict] = []
        while True:
            resp = requests.post(f"{_BASE_URL}/databases/{entity}/query", headers=self._headers, json=body, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            for page in data.get("results", []):
                rows.append({name: _extract_value(prop) for name, prop in page.get("properties", {}).items()})
                if limit is not None and len(rows) >= limit:
                    break
            if limit is not None and len(rows) >= limit:
                break
            if not data.get("has_more"):
                break
            body["start_cursor"] = data["next_cursor"]

        df = pd.DataFrame(rows)
        if columns:
            df = df[columns]
        return df.reset_index(drop=True)
