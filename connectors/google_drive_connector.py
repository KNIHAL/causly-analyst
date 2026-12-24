"""Google Drive connector -- Drive API v3 (googleapis.com), auth via a
service-account JSON key (google-auth). A service account has no personal
Drive of its own -- the target folder must be explicitly shared with the
service account's email for it to see anything. Entities are the file
*names* (Google Sheets and CSV files inside one folder); other file types
aren't tabular and are out of scope. Two files with the same name get a
" (2)", " (3)" suffix so every entity is unique. Raw Drive file IDs are
still accepted by get_schema/fetch.

Verified live against a real Drive folder (CSV + Google Sheet) and against
a mocked HTTP layer -- see tests/test_connectors_google_drive.py.
"""

from __future__ import annotations

import io

import pandas as pd
import requests
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import service_account

from .base import Connector
from .errors import ConnectionFailedError, EntityNotFoundError

_SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
_API_BASE = "https://www.googleapis.com/drive/v3"
_SHEET_MIME = "application/vnd.google-apps.spreadsheet"
_CSV_MIME = "text/csv"
_MAX_PAGES = 20


class GoogleDriveConnector(Connector):
    name = "google_drive"

    def __init__(self, service_account_json_path: str, folder_id: str) -> None:
        self._folder_id = folder_id.strip()
        self._credentials = service_account.Credentials.from_service_account_file(
            service_account_json_path, scopes=_SCOPES
        )
        self._email = getattr(self._credentials, "service_account_email", "the service account")

    def _headers(self) -> dict:
        if not self._credentials.valid:
            self._credentials.refresh(GoogleAuthRequest())
        return {"Authorization": f"Bearer {self._credentials.token}"}

    def _folder_error(self, status: int) -> ConnectionFailedError:
        if status in (403, 404):
            return ConnectionFailedError(
                f"Can't open Drive folder '{self._folder_id}'. Check the folder ID and share the folder "
                f"with {self._email} (Viewer is enough)."
            )
        if status == 429:
            return ConnectionFailedError("Google Drive rate limit hit -- wait a minute and retry.")
        return ConnectionFailedError(f"Google Drive returned HTTP {status}.")

    def test_connection(self) -> bool:
        try:
            resp = requests.get(
                f"{_API_BASE}/files/{self._folder_id}",
                headers=self._headers(),
                params={"fields": "id,mimeType", "supportsAllDrives": "true"},
                timeout=10,
            )
            return resp.status_code == 200
        except Exception:
            return False

    def _list_files(self) -> list[dict]:
        params = {
            "q": f"'{self._folder_id}' in parents and trashed = false "
            f"and (mimeType = '{_SHEET_MIME}' or mimeType = '{_CSV_MIME}')",
            "fields": "nextPageToken,files(id,name,mimeType)",
            "pageSize": 100,
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
        }
        files: list[dict] = []
        for _ in range(_MAX_PAGES):
            resp = requests.get(f"{_API_BASE}/files", headers=self._headers(), params=params, timeout=15)
            if resp.status_code >= 400:
                raise self._folder_error(resp.status_code)
            body = resp.json()
            files.extend(body.get("files", []))
            token = body.get("nextPageToken")
            if not token:
                break
            params = {**params, "pageToken": token}
        return files

    def _named_files(self) -> dict[str, dict]:
        """display name -> file meta; duplicate names get ' (2)', ' (3)'."""
        out: dict[str, dict] = {}
        for f in sorted(self._list_files(), key=lambda f: (f["name"], f["id"])):
            name, n = f["name"], 1
            while name in out:
                n += 1
                name = f"{f['name']} ({n})"
            out[name] = f
        return out

    def list_entities(self) -> list[str]:
        return sorted(self._named_files())

    def _resolve(self, entity: str) -> dict:
        files = self._named_files()
        if entity in files:
            return files[entity]
        for f in files.values():
            if f["id"] == entity:
                return f
        raise EntityNotFoundError(
            f"No file '{entity}' in the Drive folder. Available: {', '.join(sorted(files)) or '(none)'}."
        )

    def _download_as_df(self, meta: dict) -> pd.DataFrame:
        fid = meta["id"]
        if meta["mimeType"] == _SHEET_MIME:
            resp = requests.get(
                f"{_API_BASE}/files/{fid}/export", headers=self._headers(), params={"mimeType": _CSV_MIME}, timeout=30
            )
        else:
            resp = requests.get(
                f"{_API_BASE}/files/{fid}", headers=self._headers(), params={"alt": "media", "supportsAllDrives": "true"}, timeout=30
            )
        if resp.status_code == 403 and meta["mimeType"] == _SHEET_MIME:
            raise ConnectionFailedError(f"Google Sheet '{meta['name']}' can't be exported (over the 10 MB export limit?).")
        if resp.status_code >= 400:
            raise self._folder_error(resp.status_code)
        try:
            return pd.read_csv(io.BytesIO(resp.content))
        except pd.errors.EmptyDataError:
            raise ConnectionFailedError(f"'{meta['name']}' is empty -- nothing to load.") from None

    def get_schema(self, entity: str) -> dict:
        df = self._download_as_df(self._resolve(entity))
        return {"fields": list(df.columns), "field_types": {c: str(df[c].dtype) for c in df.columns}}

    def fetch(
        self,
        entity: str,
        *,
        columns: list[str] | None = None,
        limit: int | None = None,
        filters: dict | None = None,
    ) -> pd.DataFrame:
        df = self._download_as_df(self._resolve(entity))
        if columns:
            df = df[columns]
        if filters:
            for col, val in filters.items():
                df = df[df[col] == val]
        if limit is not None:
            df = df.head(limit)
        return df.reset_index(drop=True)
