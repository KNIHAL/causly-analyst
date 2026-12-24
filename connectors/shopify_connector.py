"""Shopify connector -- Admin REST API.

Two ways to authenticate (fill in one):
  * Client ID + Client secret of an app created in the Shopify Dev
    Dashboard. The connector exchanges them for an access token itself
    (client-credentials grant; the token lasts 24h and is refreshed
    automatically). The app must be installed on the store.
  * An Admin API access token (shpat_...) of a legacy custom app.

Entities: products, product_variants, orders, order_items (one row per
order line), customers, collections (manual + smart). Nested JSON is
flattened (customer_email, shipping_address_city, ...), money strings
become numbers and *_at columns become datetimes.

Orders and customers need "Protected customer data access" enabled for
the app (Dev Dashboard -> Settings -> Access requests); without it Shopify
answers 403 and we say so.

Verified live against a Shopify dev store (products, customers,
collections) and against a mocked HTTP layer -- see
tests/test_connectors_shopify.py. Orders were only mock-verified: the dev
store had none and the app had no write scope to create any.
"""

from __future__ import annotations

import json
import time

import pandas as pd
import requests

from .base import Connector
from .errors import ConnectionFailedError, EntityNotFoundError

_API_VERSION = "2025-10"
_ENTITIES = ("collections", "customers", "order_items", "orders", "product_variants", "products")
_API_FILTERS = frozenset(
    {"status", "financial_status", "fulfillment_status", "created_at_min", "created_at_max", "updated_at_min", "updated_at_max"}
)
_MAX_PAGES = 200
_PROTECTED_HINT = (
    "Shopify blocked access to protected customer data. In the Dev Dashboard open the app -> Settings -> "
    "Access requests -> Protected customer data access -> Manage, enable it, release a new version and re-install the app."
)


def _parse_next_link(link_header: str | None) -> str | None:
    if not link_header:
        return None
    for part in link_header.split(","):
        segments = part.split(";")
        if len(segments) < 2:
            continue
        url = segments[0].strip().strip("<>")
        rel = segments[1].strip()
        if rel == 'rel="next"':
            return url
    return None


def _normalize_shop(shop: str) -> str:
    s = shop.strip().lower().replace("https://", "").replace("http://", "").split("/")[0]
    return s[: -len(".myshopify.com")] if s.endswith(".myshopify.com") else s


def _flatten(row: dict, prefix: str = "", depth: int = 0) -> dict:
    out: dict = {}
    for key, val in row.items():
        if key.endswith("admin_graphql_api_id") or isinstance(val, list):
            continue
        name = f"{prefix}{key}"
        if isinstance(val, dict):
            if depth < 2:
                out.update(_flatten(val, f"{name}_", depth + 1))
            else:
                out[name] = json.dumps(val, default=str)
        else:
            out[name] = val
    return out


def _tidy(df: pd.DataFrame) -> pd.DataFrame:
    df = df.dropna(axis=1, how="all")
    for col in df.columns:
        s = df[col]
        if s.dtype != object and str(s.dtype) != "str" and not str(s.dtype).startswith("string"):
            continue
        if col.endswith("_at"):
            df[col] = pd.to_datetime(s, errors="coerce", utc=True)
        elif col != "id" and not col.endswith("_id") and not col.endswith("_name") and col not in ("sku", "phone", "zip", "handle", "title"):
            conv = pd.to_numeric(s, errors="coerce")
            if conv.notna().sum() == s.notna().sum() and s.notna().any():
                df[col] = conv
    return df.reset_index(drop=True)


class ShopifyConnector(Connector):
    name = "shopify"

    def __init__(self, shop: str, access_token: str = "", client_id: str = "", client_secret: str = "") -> None:
        self._shop = _normalize_shop(shop)
        self._base = f"https://{self._shop}.myshopify.com/admin/api/{_API_VERSION}"
        self._static_token = (access_token or "").strip()
        self._client_id = (client_id or "").strip()
        self._client_secret = (client_secret or "").strip()
        self._token = self._static_token
        self._expires_at = float("inf") if self._static_token else 0.0
        if not self._static_token and not (self._client_id and self._client_secret):
            raise ConnectionFailedError("Enter either an Admin API access token or a Client ID + Client secret.")

    # -- auth ---------------------------------------------------------------
    def _headers(self) -> dict:
        if time.time() > self._expires_at - 60:
            resp = requests.post(
                f"https://{self._shop}.myshopify.com/admin/oauth/access_token",
                json={"client_id": self._client_id, "client_secret": self._client_secret, "grant_type": "client_credentials"},
                timeout=20,
            )
            if resp.status_code != 200:
                text = resp.text.lower()
                if "app_not_installed" in text:
                    raise ConnectionFailedError(f"The app isn't installed on {self._shop}.myshopify.com. Install it from the Dev Dashboard first.")
                raise ConnectionFailedError("Shopify rejected the Client ID / Client secret (or the shop name is wrong).")
            body = resp.json()
            self._token = body["access_token"]
            self._expires_at = time.time() + int(body.get("expires_in", 86400))
        return {"X-Shopify-Access-Token": self._token}

    def test_connection(self) -> bool:
        try:
            resp = requests.get(f"{self._base}/shop.json", headers=self._headers(), timeout=15)
            return resp.status_code == 200
        except Exception:
            return False

    # -- HTTP ---------------------------------------------------------------
    def _get(self, url: str, params: dict | None = None) -> requests.Response:
        for attempt in range(4):
            resp = requests.get(url, headers=self._headers(), params=params, timeout=30)
            if resp.status_code == 429 and attempt < 3:
                time.sleep(min(float(resp.headers.get("Retry-After", 2)), 10))
                continue
            break
        if resp.status_code == 403:
            text = resp.text.lower()
            if "protected customer data" in text:
                raise ConnectionFailedError(_PROTECTED_HINT)
            if "scope" in text or "approval" in text:
                raise ConnectionFailedError(f"The Shopify app is missing a permission for this data: {resp.text[:160]}")
            raise ConnectionFailedError("Shopify denied access (403). Check the app's scopes.")
        if resp.status_code == 401:
            raise ConnectionFailedError("Shopify rejected the access token (401).")
        if resp.status_code == 404:
            raise ConnectionFailedError(f"Shop '{self._shop}.myshopify.com' not found (404). Check the shop name.")
        if resp.status_code == 429:
            raise ConnectionFailedError("Shopify rate limit hit -- wait a minute and retry.")
        if resp.status_code >= 400:
            raise ConnectionFailedError(f"Shopify returned HTTP {resp.status_code}.")
        return resp

    def _paged(self, path: str, key: str, params: dict, want: int | None) -> list[dict]:
        rows: list[dict] = []
        url: str | None = f"{self._base}/{path}.json"
        params = {**params, "limit": min(want, 250) if want else 250}
        cur: dict | None = params
        for _ in range(_MAX_PAGES):
            if not url:
                break
            resp = self._get(url, cur)
            rows.extend(resp.json().get(key, []))
            if want is not None and len(rows) >= want:
                break
            url = _parse_next_link(resp.headers.get("Link"))
            cur = None  # the next-page URL already carries cursor + params
        return rows

    # -- entities -----------------------------------------------------------
    def list_entities(self) -> list[str]:
        return list(_ENTITIES)

    def _check_entity(self, entity: str) -> None:
        if entity not in _ENTITIES:
            raise EntityNotFoundError(f"Unknown Shopify entity '{entity}'. Known: {list(_ENTITIES)}")

    def _frame(self, entity: str, api_params: dict, want: int | None) -> pd.DataFrame:
        if entity == "products":
            rows = [_flatten(r) for r in self._paged("products", "products", api_params, want)]
        elif entity == "product_variants":
            rows = []
            for p in self._paged("products", "products", api_params, None):
                for v in p.get("variants", []):
                    rows.append({**_flatten(v), "product_title": p.get("title"), "product_type": p.get("product_type"), "vendor": p.get("vendor")})
        elif entity == "orders":
            rows = [_flatten(r) for r in self._paged("orders", "orders", {"status": "any", **api_params}, want)]
        elif entity == "order_items":
            rows = []
            for o in self._paged("orders", "orders", {"status": "any", **api_params}, None):
                for li in o.get("line_items", []):
                    rows.append({
                        "order_id": o.get("id"), "order_name": o.get("name"), "created_at": o.get("created_at"),
                        "financial_status": o.get("financial_status"), "currency": o.get("currency"),
                        **{k: v for k, v in _flatten(li).items() if k not in ("id",)},
                        "line_item_id": li.get("id"),
                    })
        elif entity == "customers":
            rows = [_flatten(r) for r in self._paged("customers", "customers", api_params, want)]
        else:  # collections: manual + smart
            rows = []
            for path, kind in (("custom_collections", "manual"), ("smart_collections", "smart")):
                rows += [{**_flatten(r), "collection_type": kind} for r in self._paged(path, path, {}, None)]
        return _tidy(pd.DataFrame(rows))

    def get_schema(self, entity: str) -> dict:
        self._check_entity(entity)
        df = self._frame(entity, {}, 25)
        return {"fields": list(df.columns), "field_types": {c: str(df[c].dtype) for c in df.columns}}

    def fetch(
        self,
        entity: str,
        *,
        columns: list[str] | None = None,
        limit: int | None = None,
        filters: dict | None = None,
    ) -> pd.DataFrame:
        self._check_entity(entity)
        filters = dict(filters or {})
        api = {k: filters.pop(k) for k in list(filters) if k in _API_FILTERS and entity in ("products", "orders", "order_items", "customers")}
        simple = entity in ("products", "orders", "customers")
        df = self._frame(entity, api, limit if (simple and not filters) else None)
        for col, val in filters.items():
            if col in df.columns:
                df = df[df[col] == val]
        if limit is not None:
            df = df.head(limit)
        if columns:
            df = df[[c for c in columns if c in df.columns]]
        return df.reset_index(drop=True)
