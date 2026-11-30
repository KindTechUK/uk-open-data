"""Tests for the Department for Transport connectivity loader."""

from collections.abc import Iterator
from unittest import mock

import narwhals as nw
import pytest
import requests
from spreadsheets import ods

from uk_open_data.connectivity import api, download_connectivity, load_connectivity

TITLE = ["Connectivity scores at the lower super output level, England & Wales"]
SOURCE = ["Source: Department for Transport connectivity metric 2025"]
HEADER = [
    "LSOA21CD",
    "Employment (walking)",
    "Leisure & Community (cycling)",
    "Business (public transport)",
    "Overall (driving)",
    "Healthcare (overall)",
    "Overall",
]
# Three neighbourhoods as the file lays them out, with invented scores.
ROWS = [
    ["E01000001", 99.03, 96.46, 88.1, 71.2, 93.43, 92.74],
    ["E01000002", 61.45, 83.04, 40.0, 70.0, 71.36, 84.38],
    ["W01000003", 24.62, 38.9, 38.46, 64.88, 28.46, 38.37],
]


def _file(rows: list[list[object]]) -> bytes:
    """The published file, with a metadata sheet and the neighbourhood sheet."""
    return ods({"Metadata": [["Field", "Value"]], "LSOA": [TITLE, SOURCE, *rows]})


def _serve(monkeypatch: pytest.MonkeyPatch, content: bytes) -> mock.MagicMock:
    """Answer every request with the file, as gov.uk would."""
    get = mock.MagicMock(return_value=mock.MagicMock(status_code=200, content=content))
    monkeypatch.setattr("uk_open_data._http.requests.get", get)
    return get


@pytest.fixture(autouse=True)
def fetched_afresh() -> Iterator[None]:
    """Forget the scores read by another test."""
    api._CACHE.clear()
    yield
    api._CACHE.clear()


def test_each_neighbourhood_has_its_scores_by_mode_and_purpose(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    get = _serve(monkeypatch, _file([HEADER, *ROWS]))

    scores = nw.from_native(load_connectivity(), eager_only=True)

    assert get.call_args.args[0] == api.CONNECTIVITY_2025_URL
    assert scores.columns == [
        "geography_code",
        "walking_employment",
        "cycling_leisure_and_community",
        "public_transport_business",
        "driving_overall",
        "all_modes_healthcare",
        "all_modes_overall",
    ]
    assert scores.rows() == [
        ("E01000001", 99.03, 96.46, 88.1, 71.2, 93.43, 92.74),
        ("E01000002", 61.45, 83.04, 40.0, 70.0, 71.36, 84.38),
        ("W01000003", 24.62, 38.9, 38.46, 64.88, 28.46, 38.37),
    ]


def test_a_kept_copy_is_read_without_the_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(monkeypatch, _file([HEADER, *ROWS]))
    download_connectivity()
    api._CACHE.clear()
    down = mock.MagicMock(side_effect=requests.ConnectionError("no network"))
    monkeypatch.setattr("uk_open_data._http.requests.get", down)

    scores = nw.from_native(load_connectivity(), eager_only=True)

    down.assert_not_called()
    assert scores["geography_code"].to_list() == ["E01000001", "E01000002", "W01000003"]
    assert scores["all_modes_overall"].to_list() == [92.74, 84.38, 38.37]


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(_file([["Code", *HEADER[1:]], *ROWS]), id="no LSOA21CD column"),
        pytest.param(_file([[*HEADER, "Overall (teleport)"], *ROWS]), id="new mode"),
        pytest.param(ods({"Metadata": [["Field", "Value"]]}), id="no LSOA sheet"),
        pytest.param(b"<html><body>Moved</body></html>", id="a page, not a file"),
    ],
)
def test_a_changed_file_says_which_source_changed(
    monkeypatch: pytest.MonkeyPatch, content: bytes
) -> None:
    _serve(monkeypatch, content)

    with pytest.raises(ValueError, match="Department for Transport connectivity"):
        load_connectivity()
