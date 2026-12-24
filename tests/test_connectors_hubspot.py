"""Tests for connectors.hubspot_connector -- mocked against HubSpot CRM
API v3's documented shapes (no live account available)."""

from unittest.mock import MagicMock, patch

import pytest

from connectors.hubspot_connector import HubSpotConnector
from connectors.errors import ConnectionFailedError, EntityNotFoundError


def _resp(status_code=200, json_data=None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_data if json_data is not None else {}
    resp.raise_for_status = MagicMock()
    if status_code >= 400:
        resp.raise_for_status.side_effect = Exception(f"HTTP {status_code}")
    return resp


@pytest.fixture
def connector():
    return HubSpotConnector("fake-token")


@patch("connectors.hubspot_connector.requests.get")
def test_test_connection_true_on_200(mock_get, connector):
    mock_get.return_value = _resp(200)
    assert connector.test_connection() is True


def test_list_entities_returns_known_objects(connector):
    assert connector.list_entities() == ["companies", "contacts", "deals", "line_items", "products", "tickets"]


def test_get_schema_unknown_entity_raises(connector):
    with pytest.raises(EntityNotFoundError):
        connector.get_schema("bogus")


@patch("connectors.hubspot_connector.requests.get")
def test_get_schema_returns_property_names_and_types(mock_get, connector):
    mock_get.return_value = _resp(200, {"results": [{"name": "email", "type": "string"}]})
    schema = connector.get_schema("contacts")
    assert schema["fields"] == ["email"]
    assert schema["field_types"]["email"] == "string"


@patch("connectors.hubspot_connector.requests.get")
def test_fetch_without_filters_uses_list_endpoint_and_flattens(mock_get, connector):
    mock_get.side_effect = [
        _resp(200, {"results": [{"name": "email", "type": "string"}]}),  # properties
        _resp(200, {"results": [{"id": "1", "properties": {}}], "paging": {}}),  # ids
    ]
    with patch("connectors.hubspot_connector.requests.post") as mock_post:
        mock_post.return_value = _resp(200, {"results": [{"id": "1", "properties": {"email": "a@x.com"}}]})
        df = connector.fetch("contacts")
    assert len(df) == 1
    assert df.iloc[0]["email"] == "a@x.com"
    assert df.iloc[0]["id"] == "1"


@patch("connectors.hubspot_connector.requests.get")
@patch("connectors.hubspot_connector.requests.post")
def test_fetch_with_filters_uses_search_endpoint(mock_post, mock_get, connector):
    mock_get.return_value = _resp(200, {"results": [{"name": "email", "type": "string"}]})
    mock_post.return_value = _resp(200, {"results": [{"id": "1", "properties": {"email": "a@x.com"}}], "paging": {}})
    df = connector.fetch("contacts", columns=["email"], filters={"email": "a@x.com"})
    assert len(df) == 1
    sent_body = mock_post.call_args.kwargs["json"]
    assert sent_body["filterGroups"][0]["filters"][0] == {"propertyName": "email", "operator": "EQ", "value": "a@x.com"}


@patch("connectors.hubspot_connector.requests.get")
def test_fetch_paginates_via_after_cursor(mock_get, connector):
    mock_get.side_effect = [
        _resp(200, {"results": []}),  # properties
        _resp(200, {"results": [{"id": "1", "properties": {}}], "paging": {"next": {"after": "c1"}}}),
        _resp(200, {"results": [{"id": "2", "properties": {}}], "paging": {}}),
    ]
    df = connector.fetch("contacts", columns=["id"])
    assert len(df) == 2


@patch("connectors.hubspot_connector.requests.get")
def test_all_properties_go_in_the_batch_body_not_the_url(mock_get, connector):
    names = [f"prop_{i}" for i in range(400)]
    mock_get.side_effect = [
        _resp(200, {"results": [{"name": n, "type": "string"} for n in names]}),
        _resp(200, {"results": [{"id": "1", "properties": {}}], "paging": {}}),
    ]
    with patch("connectors.hubspot_connector.requests.post") as mock_post:
        mock_post.return_value = _resp(200, {"results": [{"id": "1", "properties": {"prop_0": "x"}}]})
        connector.fetch("contacts")
    list_call = mock_get.call_args_list[1]
    assert "properties" not in (list_call.kwargs.get("params") or {})  # no 400-name query string
    assert len(mock_post.call_args.kwargs["json"]["properties"]) == 400


@patch("connectors.hubspot_connector.requests.get")
def test_empty_columns_dropped_and_types_converted(mock_get, connector):
    mock_get.side_effect = [
        _resp(200, {"results": [
            {"name": "amount", "type": "number"}, {"name": "closedate", "type": "datetime"},
            {"name": "unused", "type": "string"}, {"name": "dealname", "type": "string"},
        ]}),
        _resp(200, {"results": [{"id": "1", "properties": {}}, {"id": "2", "properties": {}}], "paging": {}}),
    ]
    with patch("connectors.hubspot_connector.requests.post") as mock_post:
        mock_post.return_value = _resp(200, {"results": [
            {"id": "1", "properties": {"amount": "3200", "closedate": "2026-12-01T10:00:00.000Z",
                                       "unused": "", "dealname": "A"}},
            {"id": "2", "properties": {"amount": "", "closedate": "", "unused": "", "dealname": "B"}},
        ]})
        df = connector.fetch("deals")
    assert "unused" not in df.columns
    assert df["amount"].sum() == 3200 and df["amount"].dtype.kind in "if"
    assert df["amount"].isna().sum() == 1  # the empty string became a missing value
    assert df["closedate"].notna().sum() == 1


@patch("connectors.hubspot_connector.requests.get")
def test_403_gives_a_scope_message(mock_get, connector):
    mock_get.return_value = _resp(403)
    with pytest.raises(ConnectionFailedError, match="cannot read 'tickets'"):
        connector.fetch("tickets")


@patch("connectors.hubspot_connector.requests.get")
def test_requested_empty_column_is_kept(mock_get, connector):
    mock_get.side_effect = [
        _resp(200, {"results": [{"name": "email", "type": "string"}]}),
        _resp(200, {"results": [{"id": "1", "properties": {}}], "paging": {}}),
    ]
    with patch("connectors.hubspot_connector.requests.post") as mock_post:
        mock_post.return_value = _resp(200, {"results": [{"id": "1", "properties": {"email": ""}}]})
        df = connector.fetch("contacts", columns=["email"])
    assert list(df.columns) == ["id", "email"]
