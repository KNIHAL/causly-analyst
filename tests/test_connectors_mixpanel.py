"""Tests for connectors.mixpanel_connector -- mocked against Mixpanel's
documented Query/Export API shapes (no live project available)."""

import json
from unittest.mock import MagicMock, patch

import pytest

from connectors.mixpanel_connector import MixpanelConnector
from connectors.errors import ConnectionFailedError, EntityNotFoundError


def _resp(status_code=200, json_data=None, text=None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_data if json_data is not None else {}
    resp.text = text if text is not None else ""
    resp.raise_for_status = MagicMock()
    if status_code >= 400:
        resp.raise_for_status.side_effect = Exception(f"HTTP {status_code}")
    return resp


@pytest.fixture
def connector():
    return MixpanelConnector("svc-user", "svc-secret", "proj-1")


@patch("connectors.mixpanel_connector.requests.get")
def test_test_connection_true_on_200(mock_get, connector):
    mock_get.return_value = _resp(200, ["Purchase"])
    assert connector.test_connection() is True


@patch("connectors.mixpanel_connector.requests.get")
def test_test_connection_false_on_401(mock_get, connector):
    mock_get.return_value = _resp(401)
    assert connector.test_connection() is False


@patch("connectors.mixpanel_connector.requests.get")
def test_list_entities_returns_sorted_event_names(mock_get, connector):
    mock_get.return_value = _resp(200, ["Purchase", "Login"])
    assert connector.list_entities() == ["Login", "Purchase"]


def _jsonl(*events):
    return "\n".join(json.dumps(e) for e in events)


@patch("connectors.mixpanel_connector.requests.get")
def test_fetch_parses_jsonl_and_flattens_properties(mock_get, connector):
    mock_get.return_value = _resp(
        200,
        text=_jsonl(
            {"event": "Purchase", "properties": {"time": 100, "distinct_id": "u1", "amount": 20, "region": "us"}},
            {"event": "Purchase", "properties": {"time": 101, "distinct_id": "u2", "amount": 30, "region": "eu"}},
        ),
    )
    df = connector.fetch("Purchase")
    assert len(df) == 2
    assert set(df.columns) == {"event", "time", "datetime", "distinct_id", "amount", "region"}
    assert df.iloc[0]["amount"] == 20


@patch("connectors.mixpanel_connector.requests.get")
def test_fetch_unknown_event_raises(mock_get, connector):
    mock_get.return_value = _resp(404)
    with pytest.raises(EntityNotFoundError):
        connector.fetch("NoSuchEvent")


@patch("connectors.mixpanel_connector.requests.get")
def test_fetch_uses_default_7_day_range(mock_get, connector):
    mock_get.return_value = _resp(200, text="")
    connector.fetch("Purchase")
    params = mock_get.call_args.kwargs["params"]
    assert "from_date" in params and "to_date" in params


@patch("connectors.mixpanel_connector.requests.get")
def test_fetch_applies_custom_range_filters_and_columns(mock_get, connector):
    mock_get.return_value = _resp(
        200,
        text=_jsonl(
            {"event": "Purchase", "properties": {"time": 100, "distinct_id": "u1", "region": "us"}},
            {"event": "Purchase", "properties": {"time": 101, "distinct_id": "u2", "region": "eu"}},
        ),
    )
    df = connector.fetch(
        "Purchase",
        columns=["region"],
        filters={"start_date": "2026-01-01", "end_date": "2026-01-07", "region": "us"},
    )
    params = mock_get.call_args.kwargs["params"]
    assert params["from_date"] == "2026-01-01"
    assert params["to_date"] == "2026-01-07"
    assert list(df.columns) == ["region"]
    assert len(df) == 1


@pytest.mark.parametrize(
    "region,query_host,export_host",
    [("eu", "eu.mixpanel.com", "data-eu.mixpanel.com"), ("in", "in.mixpanel.com", "data-in.mixpanel.com"),
     ("us", "mixpanel.com", "data.mixpanel.com")],
)
@patch("connectors.mixpanel_connector.requests.get")
def test_region_picks_the_hosts(mock_get, region, query_host, export_host):
    c = MixpanelConnector("u", "s", "1", region=region)
    mock_get.return_value = _resp(200, ["Purchase"])
    c.list_entities()
    assert f"//{query_host}/api/query/events/names" in mock_get.call_args.args[0]
    mock_get.return_value = _resp(200, text="")
    c.fetch("Purchase")
    assert f"//{export_host}/" in mock_get.call_args.args[0]


def test_unknown_region_is_rejected():
    with pytest.raises(ValueError, match="Unknown Mixpanel region"):
        MixpanelConnector("u", "s", "1", region="mars")


@patch("connectors.mixpanel_connector.requests.get")
def test_event_names_fall_back_to_export_on_the_free_plan(mock_get, connector):
    mock_get.side_effect = [
        _resp(402),  # Query API: plan does not allow it
        _resp(200, text=_jsonl(
            {"event": "Signup", "properties": {"time": 1}},
            {"event": "Purchase", "properties": {"time": 2}},
            {"event": "Purchase", "properties": {"time": 3}},
        )),
    ]
    assert connector.list_entities() == ["Purchase", "Signup"]


@patch("connectors.mixpanel_connector.requests.get")
def test_wrong_region_reply_becomes_a_clear_error(mock_get, connector):
    mock_get.return_value = _resp(200, text="terminated early")
    with pytest.raises(ConnectionFailedError, match="another region"):
        connector.fetch("Purchase")
    assert connector.test_connection() is False


@patch("connectors.mixpanel_connector.requests.get")
def test_rows_have_datetime_and_no_bookkeeping_columns(mock_get, connector):
    mock_get.return_value = _resp(200, text=_jsonl({"event": "Purchase", "properties": {
        "time": 1798039154, "distinct_id": "u1", "amount": 29, "$insert_id": "x", "$user_id": "u1",
        "$mp_api_endpoint": "api-eu.mixpanel.com", "$mp_event_size": 148, "$browser": "Chrome"}}))
    df = connector.fetch("Purchase")
    assert df.loc[0, "datetime"].year == 2026
    assert "$insert_id" not in df.columns and "$mp_event_size" not in df.columns and "$user_id" not in df.columns
    assert df.loc[0, "$browser"] == "Chrome"


@patch("connectors.mixpanel_connector.requests.get")
def test_schema_reports_real_types(mock_get, connector):
    mock_get.return_value = _resp(200, text=_jsonl(
        {"event": "Purchase", "properties": {"time": 1798039154, "distinct_id": "u1", "amount": 29, "plan": "pro"}}))
    types = connector.get_schema("Purchase")["field_types"]
    assert types["amount"] == "number" and types["plan"] == "string" and types["datetime"] == "datetime"


@patch("connectors.mixpanel_connector.requests.get")
def test_empty_export_gives_empty_frame_with_columns(mock_get, connector):
    mock_get.return_value = _resp(200, text="")
    df = connector.fetch("Purchase")
    assert df.empty and "datetime" in df.columns


@patch("connectors.mixpanel_connector.requests.get")
def test_duplicate_events_from_export_are_counted_once(mock_get, connector):
    dup = {"event": "Purchase", "properties": {"time": 100, "distinct_id": "u1", "$insert_id": "a", "amount": 5}}
    other = {"event": "Purchase", "properties": {"time": 101, "distinct_id": "u1", "$insert_id": "b", "amount": 7}}
    no_id = {"event": "Purchase", "properties": {"time": 102, "distinct_id": "u2", "amount": 1}}
    mock_get.return_value = _resp(200, text=_jsonl(dup, dup, other, no_id, no_id))
    df = connector.fetch("Purchase")
    assert len(df) == 4  # a once, b once, and both events without an insert id kept
    assert df["amount"].sum() == 5 + 7 + 1 + 1
