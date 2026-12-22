"""WooCommerce connector -- REST API v3 on the store's own WordPress site
(<site>/wp-json/wc/v3/<resource>), auth via consumer key/secret (HTTP
Basic auth, requires HTTPS). Entities are WooCommerce's list-able
resources plus one derived entity, `order_items` (one row per order line
item). Filters are passed straight through as WooCommerce's own
list-endpoint query params (e.g. {"status": "completed"} for orders).

Verified against a real WooCommerce store (local Docker WordPress +
WooCommerce) and against a mocked HTTP layer -- see
tests/test_connectors_woocommerce.py.

Output shape (found by testing live): WooCommerce returns nested JSON
(billing, shipping, line_items, meta_data, _links). Left as dict/list cells
these are unusable for analysis, so rows are normalised: small dicts become
flat columns (billing_city), noise (_links, meta_data) is dropped and any
other nested value becomes a JSON string. Line items are available as proper
rows through the `order_items` entity.
"""

from __future__ import annotations

import json
from typing import Any

import pandas as pd
import requests

from .base import Connector
from .errors import EntityNotFoundError

_ENTITIES = frozenset({"products", "orders", "customers", "coupons", "refunds", "order_items"})
_DROP_KEYS = frozenset({"_links", "meta_data"})

_ITEM_ORDER_FIELDS = {
    "id": "order_id",
    "status": "order_status",
    "date_created": "order_date",
    "customer_id": "customer_id",
    "currency": "currency",
}
_ITEM_FIELDS = (
    "id", "product_id", "variation_id", "name", "sku", "quantity",
    "price", "subtotal", "total", "total_tax",
)


def _normalise_row(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in row.items():
        if key in _DROP_KEYS:
            continue
        if isinstance(value, dict):
            if all(not isinstance(v, (dict, list)) for v in value.values()):
                for sub, v in value.items():
                    out[f"{key}_{sub}"] = v
            else:
                out[key] = json.dumps(value)
        elif isinstance(value, list):
            out[key] = json.dumps(value)
        else:
            out[key] = value
    return out


def _order_items(orders: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for order in orders:
        base = {new: order.get(old) for old, new in _ITEM_ORDER_FIELDS.items()}
        for item in order.get("line_items") or []:
            row = dict(base)
            for field in _ITEM_FIELDS:
                row["item_id" if field == "id" else field] = item.get(field)
            rows.append(row)
    return rows


class WooCommerceConnector(Connector):
    name = "woocommerce"

    def __init__(self, site_url: str, consumer_key: str, consumer_secret: str) -> None:
        self._base = f"{site_url.rstrip('/')}/wp-json/wc/v3"
        self._auth = (consumer_key, consumer_secret)

    def _get_list(self, resource: str, params: dict) -> list[dict]:
        """GET a list endpoint and insist on a JSON list.

        A site that is not WooCommerce (or has no pretty permalinks) answers
        200 with an HTML page; that must not count as a working connection.
        """
        resp = requests.get(f"{self._base}/{resource}", auth=self._auth, params=params, timeout=10)
        resp.raise_for_status()
        try:
            data = resp.json()
        except ValueError as exc:
            raise ValueError(
                "The site did not answer with WooCommerce data. Check the site URL "
                "and that pretty permalinks are enabled."
            ) from exc
        if not isinstance(data, list):
            raise ValueError("Unexpected answer from the WooCommerce API.")
        return data

    def test_connection(self) -> bool:
        try:
            self._get_list("products", {"per_page": 1})
            return True
        except Exception:
            return False

    def list_entities(self) -> list[str]:
        return sorted(_ENTITIES)

    def _check_entity(self, entity: str) -> None:
        if entity not in _ENTITIES:
            raise EntityNotFoundError(f"Unknown WooCommerce entity '{entity}'. Known: {sorted(_ENTITIES)}")

    def get_schema(self, entity: str) -> dict:
        self._check_entity(entity)
        df = self.fetch(entity, limit=1)
        if df.empty:
            return {"fields": [], "field_types": {}}
        sample = df.iloc[0].to_dict()
        return {
            "fields": list(df.columns),
            "field_types": {k: type(v).__name__ for k, v in sample.items()},
        }

    def _fetch_rows(self, resource: str, limit: int | None, filters: dict | None) -> list[dict]:
        per_page = min(limit, 100) if limit else 100
        params: dict = dict(filters or {})
        params["per_page"] = per_page
        params["page"] = 1

        rows: list[dict] = []
        while True:
            page_items = self._get_list(resource, params)
            rows.extend(page_items)
            if limit is not None and len(rows) >= limit:
                break
            if len(page_items) < per_page:
                break
            params["page"] += 1
        return rows

    def fetch(
        self,
        entity: str,
        *,
        columns: list[str] | None = None,
        limit: int | None = None,
        filters: dict | None = None,
    ) -> pd.DataFrame:
        self._check_entity(entity)
        if entity == "order_items":
            rows = _order_items(self._fetch_rows("orders", limit, filters))
        else:
            rows = [_normalise_row(r) for r in self._fetch_rows(entity, limit, filters)]

        df = pd.DataFrame(rows)
        if limit is not None:
            df = df.head(limit)
        if columns:
            df = df[columns]
        return df.reset_index(drop=True)
