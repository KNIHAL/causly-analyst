"""Tests for connectors.shopify_connector -- mocked against Shopify's
documented Admin REST API shapes."""

from unittest.mock import MagicMock, patch

import pytest

from connectors.errors import ConnectionFailedError, EntityNotFoundError
from connectors.shopify_connector import ShopifyConnector, _normalize_shop, _parse_next_link


def _resp(status_code=200, json_data=None, link=None, text="", headers=None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_data if json_data is not None else {}
    resp.headers = {**({"Link": link} if link else {}), **(headers or {})}
    resp.text = text
    return resp


@pytest.fixture
def connector():
    return ShopifyConnector("test-shop", "fake-token")


ORDER = {
    "id": 1, "name": "#1001", "created_at": "2026-12-01T10:00:00+00:00", "financial_status": "paid", "currency": "USD",
    "total_price": "120.50", "subtotal_price": "100.00", "email": None,
    "customer": {"id": 7, "email": "a@x.com", "default_address": {"city": "Pune"}, "admin_graphql_api_id": "gid://x"},
    "line_items": [
        {"id": 11, "title": "Board", "sku": "B1", "quantity": 2, "price": "40.00", "product_id": 5, "variant_id": 6},
        {"id": 12, "title": "Wax", "sku": "W1", "quantity": 1, "price": "20.00", "product_id": 8, "variant_id": 9},
    ],
    "shipping_lines": [{"code": "x"}],
    "admin_graphql_api_id": "gid://shopify/Order/1",
}


def test_parse_next_link_extracts_next_url():
    header = '<https://x.myshopify.com/admin/api/2025-10/products.json?page_info=abc>; rel="next"'
    assert _parse_next_link(header) == "https://x.myshopify.com/admin/api/2025-10/products.json?page_info=abc"
    assert _parse_next_link('<https://x>; rel="previous"') is None
    assert _parse_next_link(None) is None


def test_normalize_shop_accepts_url_or_domain():
    assert _normalize_shop("https://My-Shop.myshopify.com/admin") == "my-shop"
    assert _normalize_shop("my-shop") == "my-shop"


def test_needs_some_credentials():
    with pytest.raises(ConnectionFailedError):
        ShopifyConnector("shop")


def test_list_entities_has_derived_tables(connector):
    assert {"orders", "order_items", "product_variants", "collections"} <= set(connector.list_entities())


def test_unknown_entity(connector):
    with pytest.raises(EntityNotFoundError):
        connector.fetch("inventory_items")


@patch("connectors.shopify_connector.requests.get")
def test_orders_are_flattened_typed_and_ask_for_all_statuses(mock_get, connector):
    mock_get.return_value = _resp(200, {"orders": [ORDER]})
    df = connector.fetch("orders")
    assert mock_get.call_args.kwargs["params"]["status"] == "any"
    assert df.loc[0, "total_price"] == 120.5  # money string -> number
    assert str(df["created_at"].dtype).startswith("datetime64")
    assert df.loc[0, "customer_email"] == "a@x.com"
    assert df.loc[0, "customer_default_address_city"] == "Pune"
    assert "line_items" not in df.columns and "shipping_lines" not in df.columns
    assert "email" not in df.columns  # all-empty columns dropped
    assert not any(c.endswith("admin_graphql_api_id") for c in df.columns)
    assert df.loc[0, "name"] == "#1001"  # '#1001' stays text


@patch("connectors.shopify_connector.requests.get")
def test_order_items_one_row_per_line(mock_get, connector):
    mock_get.return_value = _resp(200, {"orders": [ORDER]})
    df = connector.fetch("order_items")
    assert len(df) == 2
    assert df["quantity"].sum() == 3
    assert set(df["order_name"]) == {"#1001"}
    assert df.loc[0, "price"] == 40.0


@patch("connectors.shopify_connector.requests.get")
def test_product_variants_carry_product_title(mock_get, connector):
    mock_get.return_value = _resp(200, {"products": [{"id": 1, "title": "Board", "product_type": "snowboard", "variants": [
        {"id": 10, "price": "10.00", "sku": "A"}, {"id": 11, "price": "12.50", "sku": "B"}]}]})
    df = connector.fetch("product_variants")
    assert list(df["product_title"]) == ["Board", "Board"]
    assert df["price"].sum() == 22.5


@patch("connectors.shopify_connector.requests.get")
def test_collections_merge_manual_and_smart(mock_get, connector):
    mock_get.side_effect = [
        _resp(200, {"custom_collections": [{"id": 1, "title": "Hats"}]}),
        _resp(200, {"smart_collections": [{"id": 2, "title": "Sale"}]}),
    ]
    df = connector.fetch("collections")
    assert sorted(df["collection_type"]) == ["manual", "smart"]


@patch("connectors.shopify_connector.requests.get")
def test_pagination_follows_link_header(mock_get, connector):
    mock_get.side_effect = [
        _resp(200, {"customers": [{"id": 1}]}, link='<https://s/next>; rel="next"'),
        _resp(200, {"customers": [{"id": 2}]}),
    ]
    assert len(connector.fetch("customers")) == 2
    assert mock_get.call_args_list[1].args[0] == "https://s/next"


@patch("connectors.shopify_connector.requests.get")
def test_limit_columns_and_api_filter(mock_get, connector):
    mock_get.return_value = _resp(200, {"orders": [ORDER, {**ORDER, "id": 2, "name": "#1002"}]})
    df = connector.fetch("orders", columns=["name"], limit=1, filters={"financial_status": "paid"})
    assert list(df.columns) == ["name"] and len(df) == 1
    assert mock_get.call_args.kwargs["params"]["financial_status"] == "paid"


@patch("connectors.shopify_connector.requests.get")
def test_protected_customer_data_403_has_fix_hint(mock_get, connector):
    mock_get.return_value = _resp(403, text='{"errors":"[API] This app is not approved to access REST endpoints with protected customer data."}')
    with pytest.raises(ConnectionFailedError, match="Protected customer data access"):
        connector.fetch("orders")


@patch("connectors.shopify_connector.requests.get")
def test_missing_scope_403(mock_get, connector):
    mock_get.return_value = _resp(403, text="This action requires merchant approval for read_inventory scope.")
    with pytest.raises(ConnectionFailedError, match="permission"):
        connector.fetch("products")


@patch("connectors.shopify_connector.requests.get")
def test_unknown_shop_404(mock_get, connector):
    mock_get.return_value = _resp(404)
    with pytest.raises(ConnectionFailedError, match="not found"):
        connector.fetch("products")


@patch("connectors.shopify_connector.time.sleep")
@patch("connectors.shopify_connector.requests.get")
def test_429_is_retried(mock_get, _sleep, connector):
    mock_get.side_effect = [_resp(429, headers={"Retry-After": "1"}), _resp(200, {"products": [{"id": 1, "title": "x"}]})]
    assert len(connector.fetch("products")) == 1


@patch("connectors.shopify_connector.requests.post")
@patch("connectors.shopify_connector.requests.get")
def test_client_credentials_token_is_fetched_once_and_cached(mock_get, mock_post):
    mock_post.return_value = _resp(200, {"access_token": "tok1", "expires_in": 86399})
    mock_get.return_value = _resp(200, {"products": []})
    c = ShopifyConnector("shop", client_id="cid", client_secret="sec")
    c.fetch("products")
    c.fetch("products")
    assert mock_post.call_count == 1
    assert mock_post.call_args.kwargs["json"]["grant_type"] == "client_credentials"
    assert mock_get.call_args.kwargs["headers"] == {"X-Shopify-Access-Token": "tok1"}


@patch("connectors.shopify_connector.requests.post")
@patch("connectors.shopify_connector.time.time")
@patch("connectors.shopify_connector.requests.get")
def test_expired_token_is_refreshed(mock_get, mock_time, mock_post):
    mock_post.side_effect = [_resp(200, {"access_token": "t1", "expires_in": 100}), _resp(200, {"access_token": "t2", "expires_in": 100})]
    mock_get.return_value = _resp(200, {"products": []})
    mock_time.return_value = 1000.0
    c = ShopifyConnector("shop", client_id="cid", client_secret="sec")
    c.fetch("products")
    mock_time.return_value = 1200.0
    c.fetch("products")
    assert mock_post.call_count == 2
    assert mock_get.call_args.kwargs["headers"] == {"X-Shopify-Access-Token": "t2"}


@patch("connectors.shopify_connector.requests.post")
def test_app_not_installed_message(mock_post):
    mock_post.return_value = _resp(400, text="<title>400 - Oauth error app_not_installed</title>")
    c = ShopifyConnector("shop", client_id="cid", client_secret="sec")
    with pytest.raises(ConnectionFailedError, match="isn't installed"):
        c.fetch("products")
    assert c.test_connection() is False
