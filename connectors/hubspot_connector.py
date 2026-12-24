"""HubSpot connector -- CRM API v3 (api.hubapi.com), auth via a private app
access token or service key (Bearer). Entities are HubSpot's CRM object types
(contacts, companies, deals, tickets, products, line_items); each record's
`properties` map is flattened into columns alongside its `id`. Plain list
(GET) plus batch read when no filters are given; the /search endpoint (POST)
when filters are given, since HubSpot's plain list endpoint has no generic
equality-filter support.

Verified against a live HubSpot CRM account (50 contacts, 41 companies, 20
deals) and against a mocked HTTP layer -- see tests/test_connectors_hubspot.py.

Found by testing live, and handled here:
- A contact has ~400 properties; asking for all of them in the GET query string
  fails with HTTP 431, so records are listed by id and read with batch/read
  (properties travel in the request body).
- Most properties are empty on any given account (150-200 empty columns per
  object), which buries the useful ones, so columns that are empty everywhere
  are dropped (columns the caller asked for are kept).
- HubSpot returns every value as a string; numbers, dates and booleans are
  converted using the property's declared type so sums and date maths work.
- A token without the scope for an object gets a plain "no access" message
  instead of a raw 403.
"""

from __future__ import annotations

import time

import pandas as pd
import requests

from .base import Connector
from .errors import ConnectionFailedError, EntityNotFoundError

_BASE_URL = "https://api.hubapi.com/crm/v3"
_ENTITIES = frozenset({"contacts", "companies", "deals", "tickets", "products", "line_items"})
_BATCH = 100  # HubSpot's batch/read and page size maximum


class HubSpotConnector(Connector):
    name = "hubspot"

    def __init__(self, access_token: str) -> None:
        self._headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}

    # -- http ---------------------------------------------------------------------

    def _send(self, method: str, url: str, entity: str | None = None, **kwargs):
        """One HubSpot call: waits out 429s, turns 401/403 into plain messages."""
        send = requests.get if method == "GET" else requests.post
        for attempt in range(4):
            resp = send(url, headers=self._headers, timeout=20, **kwargs)
            if resp.status_code == 429 and attempt < 3:
                time.sleep(2.0 * (attempt + 1))
                continue
            break
        if resp.status_code == 401:
            raise ConnectionFailedError("HubSpot rejected the token. Check that it is correct and not revoked.")
        if resp.status_code == 403:
            what = f"'{entity}'" if entity else "this data"
            raise ConnectionFailedError(
                f"This HubSpot token cannot read {what}. Add the matching read scope "
                "(for example crm.objects.contacts.read) to the private app or service key."
            )
        resp.raise_for_status()
        return resp

    # -- connector interface -------------------------------------------------------

    def test_connection(self) -> bool:
        try:
            resp = requests.get(f"{_BASE_URL}/objects/contacts", headers=self._headers, params={"limit": 1}, timeout=10)
            return resp.status_code == 200
        except Exception:
            return False

    def list_entities(self) -> list[str]:
        return sorted(_ENTITIES)

    def _check_entity(self, entity: str) -> None:
        if entity not in _ENTITIES:
            raise EntityNotFoundError(f"Unknown HubSpot entity '{entity}'. Known: {sorted(_ENTITIES)}")

    def _properties(self, entity: str) -> list[dict]:
        resp = self._send("GET", f"{_BASE_URL}/properties/{entity}", entity)
        return resp.json().get("results", [])

    def get_schema(self, entity: str) -> dict:
        self._check_entity(entity)
        props = self._properties(entity)
        return {"fields": [p["name"] for p in props], "field_types": {p["name"]: p.get("type", "string") for p in props}}

    @staticmethod
    def _flatten(item: dict) -> dict:
        return {"id": item.get("id"), **item.get("properties", {})}

    def _batch_read(self, entity: str, ids: list[str], props: list[str]) -> list[dict]:
        found: dict[str, dict] = {}
        for i in range(0, len(ids), _BATCH):
            body = {"properties": props, "inputs": [{"id": x} for x in ids[i : i + _BATCH]]}
            resp = self._send("POST", f"{_BASE_URL}/objects/{entity}/batch/read", entity, json=body)
            for item in resp.json().get("results", []):
                found[item["id"]] = self._flatten(item)
        return [found[x] for x in ids if x in found]

    def fetch(
        self,
        entity: str,
        *,
        columns: list[str] | None = None,
        limit: int | None = None,
        filters: dict | None = None,
    ) -> pd.DataFrame:
        self._check_entity(entity)
        schema = self._properties(entity)
        types = {p["name"]: p.get("type", "string") for p in schema}
        wanted = [c for c in columns if c != "id"] if columns else [p["name"] for p in schema]
        page_size = min(limit, _BATCH) if limit else _BATCH
        rows: list[dict] = []

        if filters:
            body: dict = {
                "filterGroups": [
                    {"filters": [{"propertyName": k, "operator": "EQ", "value": v} for k, v in filters.items()]}
                ],
                "properties": wanted,
                "limit": page_size,
            }
            while True:
                data = self._send("POST", f"{_BASE_URL}/objects/{entity}/search", entity, json=body).json()
                rows.extend(self._flatten(item) for item in data.get("results", []))
                after = data.get("paging", {}).get("next", {}).get("after")
                if not after or (limit is not None and len(rows) >= limit):
                    break
                body["after"] = after
        else:
            ids: list[str] = []
            listed: list[dict] = []
            params: dict = {"limit": page_size}
            while True:
                data = self._send("GET", f"{_BASE_URL}/objects/{entity}", entity, params=params).json()
                for item in data.get("results", []):
                    ids.append(item["id"])
                    listed.append(self._flatten(item))
                after = data.get("paging", {}).get("next", {}).get("after")
                if not after or (limit is not None and len(ids) >= limit):
                    break
                params["after"] = after
            if limit is not None:
                ids, listed = ids[:limit], listed[:limit]
            # Properties go in the request body (batch/read): a GET query string with ~400 of them is rejected.
            rows = self._batch_read(entity, ids, wanted) if wanted and ids else listed

        df = pd.DataFrame(rows).reindex(columns=["id"] + wanted)
        if limit is not None:
            df = df.head(limit)
        return self._tidy(df, types, keep={"id", *(columns or [])})

    @staticmethod
    def _tidy(df: pd.DataFrame, types: dict[str, str], keep: set[str]) -> pd.DataFrame:
        """Drop columns that are empty everywhere, then give the rest real types."""
        df = df.mask(df == "")
        empty = [c for c in df.columns if c not in keep and df[c].isna().all()]
        df = df.drop(columns=empty)
        for col in df.columns:
            kind = types.get(col)
            if kind == "number":
                df[col] = pd.to_numeric(df[col], errors="coerce")
            elif kind in ("date", "datetime"):
                df[col] = pd.to_datetime(df[col], utc=True, errors="coerce")
            elif kind == "bool":
                df[col] = df[col].map({"true": True, "false": False})
        return df.reset_index(drop=True)
