"""
Unit tests for the KindTech ONS API.

External web requests are mocked to ensure tests are isolated and repeatable.
The catalog (CSV-based) is not mocked — it loads real dataset metadata.
"""

import unittest.mock as mock
import warnings

import pandas as pd
import pytest
import requests

from uk_open_data import _http
from uk_open_data.ons import list_tables, load_ons
from uk_open_data.ons.api import _extract_year_from_time

CSV_RESPONSE = "DATE,GEOGRAPHY_NAME,OBS_VALUE\n2023,England,12345\n2023,Wales,6789\n"


@pytest.mark.parametrize(
    ("time_value", "expected"),
    [("2020", 2020), ("2018...2022", 2018), ("2020Q1", 2020), ("latest", None)],
)
def test_extract_year_from_time(time_value, expected):
    assert _extract_year_from_time(time_value) == expected


@mock.patch("uk_open_data._http.requests.get")
def test_load_ons_basic(mock_get):
    """Test loading ONS data returns a DataFrame."""
    mock_response = mock.MagicMock()
    mock_response.text = CSV_RESPONSE
    mock_response.raise_for_status = mock.MagicMock()
    mock_get.return_value = mock_response

    result = load_ons("NM_1_1")

    assert isinstance(result, pd.DataFrame)
    assert len(result) == 2
    assert "obs_value" in result.columns
    mock_get.assert_called_once()
    call_url = mock_get.call_args[0][0]
    assert "NM_1_1" in call_url
    assert ".data.csv" in call_url


@mock.patch("uk_open_data._http.requests.get")
def test_load_ons_with_params(mock_get):
    """Test that query parameters are passed to the URL."""
    mock_response = mock.MagicMock()
    mock_response.text = CSV_RESPONSE
    mock_response.raise_for_status = mock.MagicMock()
    mock_get.return_value = mock_response

    load_ons("NM_1_1", geography="TYPE480", time="latest")

    call_url = mock_get.call_args[0][0]
    assert "geography=TYPE480" in call_url
    assert "time=latest" in call_url


@mock.patch("uk_open_data._http.requests.get")
def test_load_ons_list_params(mock_get):
    """Test that list parameters are joined with commas."""
    mock_response = mock.MagicMock()
    mock_response.text = CSV_RESPONSE
    mock_response.raise_for_status = mock.MagicMock()
    mock_get.return_value = mock_response

    load_ons("NM_1_1", measures=[20100, 20201])

    call_url = mock_get.call_args[0][0]
    assert "measures=20100%2C20201" in call_url


@mock.patch("uk_open_data._http.requests.get")
def test_load_ons_html_error(mock_get):
    """Test that an HTML error page raises ValueError."""
    mock_response = mock.MagicMock()
    mock_response.text = "<!DOCTYPE html><html><body>Error</body></html>"
    mock_response.raise_for_status = mock.MagicMock()
    mock_get.return_value = mock_response

    with pytest.raises(ValueError, match="does not exist"):
        load_ons("NM_INVALID_999")


@mock.patch("uk_open_data._http.requests.get")
def test_load_ons_request_error(mock_get):
    """Test that a request error propagates."""
    mock_get.side_effect = requests.exceptions.RequestException("Connection error")

    with pytest.raises(requests.exceptions.RequestException):
        load_ons("NM_1_1")


def test_load_ons_asks_again_when_nomis_is_busy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A source that is briefly down is asked again before the call fails."""
    monkeypatch.setattr(_http, "ATTEMPTS", 3)
    busy = mock.MagicMock(status_code=503)
    answer = mock.MagicMock(status_code=200, text=CSV_RESPONSE)
    get = mock.Mock(side_effect=[busy, answer])

    with mock.patch("uk_open_data._http.requests.get", get):
        result = load_ons("NM_1_1")

    assert get.call_count == 2
    assert list(result["obs_value"]) == [12345, 6789]


def test_load_ons_gives_up_when_nomis_stays_busy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_http, "ATTEMPTS", 3)
    busy = mock.MagicMock(status_code=503)
    busy.raise_for_status.side_effect = requests.HTTPError("503 Service Unavailable")
    get = mock.Mock(return_value=busy)

    with (
        mock.patch("uk_open_data._http.requests.get", get),
        pytest.raises(requests.HTTPError),
    ):
        load_ons("NM_1_1")

    assert get.call_count == 3


def test_load_ons_asks_again_after_a_dropped_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_http, "ATTEMPTS", 3)
    answer = mock.MagicMock(status_code=200, text=CSV_RESPONSE)
    get = mock.Mock(side_effect=[requests.ConnectionError("reset"), answer])

    with mock.patch("uk_open_data._http.requests.get", get):
        result = load_ons("NM_1_1")

    assert get.call_count == 2
    assert len(result) == 2


def test_load_ons_does_not_ask_a_slow_source_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A source too slow to answer would only be slow again, so it is not retried."""
    monkeypatch.setattr(_http, "ATTEMPTS", 3)
    get = mock.Mock(side_effect=requests.ReadTimeout("read timed out"))

    with (
        mock.patch("uk_open_data._http.requests.get", get),
        pytest.raises(requests.ReadTimeout),
    ):
        load_ons("NM_1_1")

    assert get.call_count == 1


@mock.patch("uk_open_data._http.requests.get")
def test_load_ons_says_who_is_asking(mock_get: mock.Mock) -> None:
    """Every request names the package, so a source can tell who is asking."""
    mock_get.return_value = mock.MagicMock(status_code=200, text=CSV_RESPONSE)

    load_ons("NM_1_1")

    agent = mock_get.call_args.kwargs["headers"]["User-Agent"]
    assert agent.startswith("uk-open-data/")
    assert agent.endswith("(+https://github.com/KindTechUK/uk-open-data)")


def test_list_tables_returns_dataframe():
    """Test that list_tables returns a DataFrame with expected columns."""
    result = list_tables()

    assert isinstance(result, pd.DataFrame)
    assert len(result) > 0
    assert "id" in result.columns
    assert "name" in result.columns


def test_list_tables_filter_by_name():
    """Test filtering tables by name substring."""
    result = list_tables(name="population")

    assert isinstance(result, pd.DataFrame)
    assert len(result) > 0
    assert all("population" in row.lower() for row in result["name"])


def _nomis_page(value: str, rows: range, total: int) -> mock.MagicMock:
    """An answer from Nomis: some rows of a query, each saying where it is."""
    lines = "".join(f"{value},{row},{total}\n" for row in rows)
    return mock.MagicMock(text=f"OBS_VALUE,RECORD_OFFSET,RECORD_COUNT\n{lines}")


@mock.patch("uk_open_data._http.requests.get")
def test_load_ons_reads_every_page(mock_get: mock.Mock) -> None:
    """A table longer than Nomis sends at once comes back whole."""
    full_page = _nomis_page("1", range(25000), 25003)
    last_page = _nomis_page("2", range(25000, 25003), 25003)
    mock_get.side_effect = [full_page, last_page]

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        result = load_ons("NM_1_1")

    assert len(result) == 25003
    assert "recordoffset=25000" in mock_get.call_args_list[1][0][0]
    assert not caught


@mock.patch("uk_open_data._http.requests.get")
def test_load_ons_refuses_a_page_sent_again(mock_get: mock.Mock) -> None:
    """Nomis sending the same full page again is refused, not read for ever."""
    mock_get.return_value = _nomis_page("1", range(25000), 50000)

    with pytest.raises(ValueError, match="same rows"):
        load_ons("NM_1_1")


@mock.patch("uk_open_data._http.requests.get")
def test_load_ons_sends_a_query_with_recordlimit_once(mock_get: mock.Mock) -> None:
    """A query that asks for a slice of a table gets the slice, not the table."""
    mock_get.return_value = _nomis_page("1", range(25000), 80000)

    result = load_ons("NM_1_1", recordlimit=25000)

    assert len(result) == 25000
    mock_get.assert_called_once()


@mock.patch("uk_open_data._http.requests.get")
def test_load_ons_sends_a_query_with_a_uid_once(mock_get: mock.Mock) -> None:
    """Nomis sets a query with a UID no limit, so it is asked once."""
    mock_get.return_value = _nomis_page("1", range(25000), 25000)

    result = load_ons("NM_1_1", uid="0x1")

    assert len(result) == 25000
    mock_get.assert_called_once()


@mock.patch("uk_open_data._http.requests.get")
def test_load_ons_reads_exactly_25000_rows_in_one_request(mock_get: mock.Mock) -> None:
    """A table of one full page needs no request past its last row."""
    mock_get.return_value = _nomis_page("1", range(25000), 25000)

    result = load_ons("NM_1_1")

    assert len(result) == 25000
    mock_get.assert_called_once()


@mock.patch("uk_open_data._http.requests.get")
def test_load_ons_counts_a_row_with_a_line_break_as_one(mock_get: mock.Mock) -> None:
    """A quoted line break in a row doesn't make a full page look short."""
    full_page = _nomis_page("1", range(25000), 25002)
    full_page.text = full_page.text.replace("1,0,25002", '"two\nlines",0,25002', 1)
    last_page = _nomis_page("2", range(25000, 25002), 25002)
    mock_get.side_effect = [full_page, last_page]

    result = load_ons("NM_1_1")

    assert len(result) == 25002
    assert mock_get.call_count == 2


@mock.patch("uk_open_data._http.requests.get")
def test_load_ons_csv_parse_error(mock_get):
    """Test that unparseable CSV raises ValueError."""
    mock_response = mock.MagicMock()
    # Empty text triggers an EmptyDataError from pandas, which gets
    # wrapped as a ValueError by load_ons.
    mock_response.text = ""
    mock_response.raise_for_status = mock.MagicMock()
    mock_get.return_value = mock_response

    with pytest.raises(ValueError, match="Failed to parse"):
        load_ons("NM_1_1")


def test_list_tables_filter_by_source():
    """Test filtering tables by source name."""
    result = list_tables(source="nomis")

    assert isinstance(result, pd.DataFrame)


@mock.patch("uk_open_data._http.requests.get")
def test_load_ons_normalize_false(mock_get):
    """Test that normalize=False preserves original UPPER_CASE columns."""
    mock_response = mock.MagicMock()
    mock_response.text = CSV_RESPONSE
    mock_response.raise_for_status = mock.MagicMock()
    mock_get.return_value = mock_response

    result = load_ons("NM_1_1", normalize=False)

    assert "OBS_VALUE" in result.columns
    assert "GEOGRAPHY_NAME" in result.columns


@mock.patch("uk_open_data._http.requests.get")
def test_load_ons_normalize_default(mock_get):
    """Test that columns are lowercased by default."""
    mock_response = mock.MagicMock()
    mock_response.text = CSV_RESPONSE
    mock_response.raise_for_status = mock.MagicMock()
    mock_get.return_value = mock_response

    result = load_ons("NM_1_1")

    assert "obs_value" in result.columns
    assert "geography_name" in result.columns
    assert "OBS_VALUE" not in result.columns


def test_is_valid_dataset():
    """Test the is_valid_dataset catalog function."""
    from uk_open_data.ons._catalog import is_valid_dataset

    assert is_valid_dataset("NM_1_1") is True
    assert is_valid_dataset("TOTALLY_FAKE_999") is False
