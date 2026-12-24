"""Tests for connectors.google_drive_connector -- mocked against Drive
API v3's documented REST shapes. Credential loading + token refresh are
mocked so no real JSON key file or network call to Google is needed."""

from unittest.mock import MagicMock, patch

import pytest

from connectors.errors import ConnectionFailedError, EntityNotFoundError
from connectors.google_drive_connector import GoogleDriveConnector

SHEET = "application/vnd.google-apps.spreadsheet"


def _resp(status_code=200, json_data=None, content=None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_data or {}
    resp.content = content or b""
    return resp


def _listing(*files, token=None):
    body = {"files": [{"id": i, "name": n, "mimeType": m} for i, n, m in files]}
    if token:
        body["nextPageToken"] = token
    return _resp(200, body)


@pytest.fixture
def connector():
    with patch("connectors.google_drive_connector.service_account.Credentials.from_service_account_file") as mock_creds:
        creds = MagicMock()
        creds.valid = True
        creds.token = "fake-access-token"
        creds.service_account_email = "bot@proj.iam.gserviceaccount.com"
        mock_creds.return_value = creds
        yield GoogleDriveConnector("fake-key.json", "folder-123")


@patch("connectors.google_drive_connector.requests.get")
def test_test_connection_checks_the_folder(mock_get, connector):
    mock_get.return_value = _resp(200)
    assert connector.test_connection() is True
    assert "folder-123" in mock_get.call_args.args[0]


@pytest.mark.parametrize("status", [403, 404])
@patch("connectors.google_drive_connector.requests.get")
def test_test_connection_false_when_folder_not_visible(mock_get, connector, status):
    mock_get.return_value = _resp(status)
    assert connector.test_connection() is False


@patch("connectors.google_drive_connector.requests.get")
def test_list_entities_returns_file_names(mock_get, connector):
    mock_get.return_value = _listing(("f2", "sales.csv", "text/csv"), ("f1", "Budget", SHEET))
    assert connector.list_entities() == ["Budget", "sales.csv"]


@patch("connectors.google_drive_connector.requests.get")
def test_duplicate_names_get_suffix(mock_get, connector):
    mock_get.return_value = _listing(("b", "orders", SHEET), ("a", "orders", "text/csv"))
    assert connector.list_entities() == ["orders", "orders (2)"]


@patch("connectors.google_drive_connector.requests.get")
def test_list_follows_pagination(mock_get, connector):
    mock_get.side_effect = [
        _listing(("f1", "a.csv", "text/csv"), token="T2"),
        _listing(("f2", "b.csv", "text/csv")),
    ]
    assert connector.list_entities() == ["a.csv", "b.csv"]
    assert mock_get.call_args_list[1].kwargs["params"]["pageToken"] == "T2"


@pytest.mark.parametrize("status", [403, 404])
@patch("connectors.google_drive_connector.requests.get")
def test_list_unreadable_folder_gives_share_hint(mock_get, connector, status):
    mock_get.return_value = _resp(status)
    with pytest.raises(ConnectionFailedError, match="share the folder"):
        connector.list_entities()


@patch("connectors.google_drive_connector.requests.get")
def test_unknown_entity_lists_available(mock_get, connector):
    mock_get.return_value = _listing(("f1", "sales.csv", "text/csv"))
    with pytest.raises(EntityNotFoundError, match="sales.csv"):
        connector.get_schema("nope")


@patch("connectors.google_drive_connector.requests.get")
def test_fetch_csv_by_name_downloads_via_media(mock_get, connector):
    mock_get.side_effect = [
        _listing(("f1", "sales.csv", "text/csv")),
        _resp(200, content=b"id,region\n1,us\n2,eu\n"),
    ]
    df = connector.fetch("sales.csv")
    assert list(df.columns) == ["id", "region"] and len(df) == 2
    assert mock_get.call_args_list[1].kwargs["params"]["alt"] == "media"


@patch("connectors.google_drive_connector.requests.get")
def test_fetch_by_raw_file_id_still_works(mock_get, connector):
    mock_get.side_effect = [
        _listing(("f1", "sales.csv", "text/csv")),
        _resp(200, content=b"id\n1\n"),
    ]
    assert len(connector.fetch("f1")) == 1


@patch("connectors.google_drive_connector.requests.get")
def test_fetch_google_sheet_uses_export_endpoint(mock_get, connector):
    mock_get.side_effect = [
        _listing(("f2", "Budget", SHEET)),
        _resp(200, content=b"id,amount\n1,10\n"),
    ]
    assert len(connector.fetch("Budget")) == 1
    assert mock_get.call_args_list[1].kwargs["params"] == {"mimeType": "text/csv"}


@patch("connectors.google_drive_connector.requests.get")
def test_fetch_applies_columns_filters_limit(mock_get, connector):
    mock_get.side_effect = [
        _listing(("f1", "sales.csv", "text/csv")),
        _resp(200, content=b"id,region\n1,us\n2,eu\n3,us\n"),
    ]
    df = connector.fetch("sales.csv", columns=["region"], filters={"region": "us"}, limit=1)
    assert list(df.columns) == ["region"] and len(df) == 1


@patch("connectors.google_drive_connector.requests.get")
def test_empty_file_gives_clear_error(mock_get, connector):
    mock_get.side_effect = [_listing(("f1", "e.csv", "text/csv")), _resp(200, content=b"")]
    with pytest.raises(ConnectionFailedError, match="empty"):
        connector.fetch("e.csv")


@patch("connectors.google_drive_connector.requests.get")
def test_oversized_sheet_export_gives_clear_error(mock_get, connector):
    mock_get.side_effect = [_listing(("f2", "Big", SHEET)), _resp(403)]
    with pytest.raises(ConnectionFailedError, match="10 MB"):
        connector.fetch("Big")
