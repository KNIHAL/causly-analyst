"""Mixpanel connector -- Query API + Export API, auth via a Mixpanel service
account (username + secret, HTTP Basic auth), a project_id and the project's
data region (us, eu or in).

An entity is an event name (e.g. "Purchase") -- its raw event occurrences
are the rows, event properties are the columns (flattened; keys vary per
event so schema/columns are sampled, not fixed). filters supports
{"start_date": ..., "end_date": ...} (default: last 7 days, "YYYY-MM-DD")
plus any other key as an exact-match property filter, applied client-side
after export since the raw Export API has no generic property filter.

Verified against a live Mixpanel project on the free plan (EU region) and
against a mocked HTTP layer -- see tests/test_connectors_mixpanel.py.

Found by testing live, and handled here:
- Projects live in one of three regions with different hosts; the US hosts
  answer 200 "terminated early" for an EU project. A `region` setting picks
  the hosts, and that reply is turned into a "wrong region?" message.
- The free plan rejects the Query API (HTTP 402), so event names fall back to
  the Export API (the distinct events of the last 7 days).
- The Export API can return the same event more than once (Mixpanel removes
  duplicates only later: 69 lines for 60 events sent), so events sharing an
  event name, distinct_id and `$insert_id` are counted once.
- Rows get a real `datetime` column (the raw `time` is epoch seconds in the
  project's timezone); Mixpanel's internal `$mp_*`/`$insert_id` bookkeeping
  properties are dropped; column types come from the data, not "string".
"""

from __future__ import annotations

import json
import time
from datetime import date, timedelta

import pandas as pd
import requests

from .base import Connector
from .errors import ConnectionFailedError, EntityNotFoundError

# region -> (Query API base, Export API URL)
_REGIONS = {
    "us": ("https://mixpanel.com/api/query", "https://data.mixpanel.com/api/2.0/export"),
    "eu": ("https://eu.mixpanel.com/api/query", "https://data-eu.mixpanel.com/api/2.0/export"),
    "in": ("https://in.mixpanel.com/api/query", "https://data-in.mixpanel.com/api/2.0/export"),
}
_NOISE_KEYS = frozenset({"time", "distinct_id", "$insert_id", "$user_id"})
_MAX_ROWS = 200_000  # a safety cap on one export
_FIXED_COLUMNS = ["event", "time", "datetime", "distinct_id"]


class MixpanelConnector(Connector):
    name = "mixpanel"

    def __init__(
        self, service_account_username: str, service_account_secret: str, project_id: str, region: str = "us"
    ) -> None:
        region = (region or "us").strip().lower()
        if region not in _REGIONS:
            raise ValueError(f"Unknown Mixpanel region '{region}'. Use one of: us, eu, in.")
        self._auth = (service_account_username, service_account_secret)
        self._project_id = project_id
        self._query_base, self._export_url = _REGIONS[region]
        self._region = region

    # -- http ----------------------------------------------------------------------

    def _get(self, url: str, params: dict, timeout: int = 30):
        for attempt in range(4):
            resp = requests.get(url, auth=self._auth, params=params, timeout=timeout)
            if resp.status_code == 429 and attempt < 3:
                time.sleep(2.0 * (attempt + 1))
                continue
            break
        if resp.status_code in (401, 403):
            raise ConnectionFailedError(
                "Mixpanel rejected the service account. Check the username, secret and project ID, and that "
                "the service account is added to this project."
            )
        return resp

    def _export_lines(self, start_date: str, end_date: str, event: str | None = None) -> list[dict]:
        params = {"from_date": start_date, "to_date": end_date, "project_id": self._project_id}
        if event:
            params["event"] = json.dumps([event])
        resp = self._get(self._export_url, params, timeout=60)
        if resp.status_code == 404:
            raise EntityNotFoundError(f"No Mixpanel event '{event}' (or no data in range).")
        resp.raise_for_status()
        out: list[dict] = []
        for line in resp.text.strip().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except ValueError as exc:
                raise ConnectionFailedError(
                    f"Mixpanel answered with '{line[:40]}' instead of data. The project is probably in another "
                    f"region than '{self._region}'; try eu or in."
                ) from exc
            if len(out) >= _MAX_ROWS:
                break
        return out

    def _event_names(self) -> list[str]:
        resp = self._get(f"{self._query_base}/events/names", {"type": "general", "project_id": self._project_id}, 15)
        if resp.status_code == 200:
            names = resp.json()
            if isinstance(names, list):
                return sorted(names)
        elif resp.status_code != 402:  # 402 = the plan has no Query API (free plan): use Export below
            resp.raise_for_status()
        end = date.today()
        events = self._export_lines((end - timedelta(days=7)).isoformat(), end.isoformat())
        return sorted({e.get("event") for e in events if e.get("event")})

    # -- connector interface -------------------------------------------------------

    def test_connection(self) -> bool:
        try:
            self._event_names()
            return True
        except Exception:
            return False

    def list_entities(self) -> list[str]:
        return self._event_names()

    @staticmethod
    def _rows(events: list[dict]) -> list[dict]:
        rows = []
        seen: set[tuple] = set()
        for raw in events:
            props = raw.get("properties", {})
            insert_id = props.get("$insert_id")
            if insert_id is not None:
                key = (raw.get("event"), props.get("distinct_id"), insert_id)
                if key in seen:
                    continue
                seen.add(key)
            row = {"event": raw.get("event"), "time": props.get("time"), "distinct_id": props.get("distinct_id")}
            for k, v in props.items():
                if k in _NOISE_KEYS or k.startswith("$mp_") or k.startswith("mp_"):
                    continue
                row[k] = v
            rows.append(row)
        return rows

    @staticmethod
    def _frame(rows: list[dict]) -> pd.DataFrame:
        df = pd.DataFrame(rows)
        for col in _FIXED_COLUMNS:
            if col not in df.columns:
                df[col] = None
        df["datetime"] = pd.to_datetime(pd.to_numeric(df["time"], errors="coerce"), unit="s")
        rest = [c for c in df.columns if c not in _FIXED_COLUMNS]
        return df[_FIXED_COLUMNS + rest]

    def get_schema(self, entity: str) -> dict:
        end = date.today()
        events = self._export_lines((end - timedelta(days=7)).isoformat(), end.isoformat(), entity)
        df = self._frame(self._rows(events))
        types = {}
        for col in df.columns:
            kind = df[col].dtype.kind
            types[col] = "number" if kind in "if" else "datetime" if kind == "M" else "string"
        return {"fields": list(df.columns), "field_types": types}

    def fetch(
        self,
        entity: str,
        *,
        columns: list[str] | None = None,
        limit: int | None = None,
        filters: dict | None = None,
    ) -> pd.DataFrame:
        filters = dict(filters or {})
        end = filters.pop("end_date", date.today().isoformat())
        start = filters.pop("start_date", (date.today() - timedelta(days=7)).isoformat())

        df = self._frame(self._rows(self._export_lines(start, end, entity)))
        for col, val in filters.items():
            df = df[df[col] == val]
        if limit is not None:
            df = df.head(limit)
        if columns:
            df = df[columns]
        return df.reset_index(drop=True)
