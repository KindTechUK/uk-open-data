"""Tests for the ONS Rural Urban Classification loader."""

from collections.abc import Iterator
from typing import Any
from unittest import mock

import narwhals as nw
import pytest
import requests

from uk_open_data.analyses import clear_caches
from uk_open_data.rural_urban import (
    download_rural_urban,
    kept_rural_urban_note,
    load_rural_urban,
)

SERVICE = (
    "https://services1.arcgis.com/ESMARspQHYMw9BZ9/arcgis/rest/services/"
    "LSOA21_RUC21_EW_LU/FeatureServer"
)


def _feature(code: str, name: str, ruc: str, ruc_name: str, flag: str) -> dict:
    """One neighbourhood as the table's GeoJSON answer gives it."""
    return {
        "type": "Feature",
        "id": 1,
        "geometry": None,
        "properties": {
            "LSOA21CD": code,
            "LSOA21NM": name,
            "LSOA21NMW": name,
            "RUC21CD": ruc,
            "RUC21NM": ruc_name,
            "Urban_rural_flag": flag,
            "ObjectId": 1,
        },
    }


# Four neighbourhoods, over two pages, with invented classes.
FIRST_PAGE = [
    _feature(
        "E01000001",
        "City of London 001A",
        "UN1",
        "Urban: Nearer to a major town or city",
        "Urban",
    ),
    _feature(
        "E01019000",
        "Eden 001A",
        "RSF1",
        "Smaller rural: Further from a major town or city",
        "Rural",
    ),
    _feature(
        "W01000001",
        "Isle of Anglesey 001A",
        "RLN1",
        "Larger rural: Nearer to a major town or city",
        "Rural",
    ),
]
SECOND_PAGE = [
    _feature(
        "W01001444",
        "Blaenau Gwent 005B",
        "UF1",
        "Urban: Further from a major town or city",
        "Urban",
    ),
]


def _answer(body: dict) -> mock.MagicMock:
    """A reply from the service that holds ``body``."""
    return mock.MagicMock(status_code=200, json=mock.MagicMock(return_value=body))


def _serve(
    monkeypatch: pytest.MonkeyPatch, *pages: list[dict[str, Any]]
) -> mock.MagicMock:
    """Answer as the table does: it lists itself, then gives its rows by page.

    A page says the table has more rows when another page follows it.
    """
    starts = [sum(len(page) for page in pages[:n]) for n in range(len(pages))]

    def get(url: str, params: dict[str, Any], **_: Any) -> mock.MagicMock:
        if url == SERVICE:
            # A table is listed as a table, not a layer.
            return _answer({"layers": [], "tables": [{"id": 0}]})
        assert url == f"{SERVICE}/0/query"
        index = starts.index(params.get("resultOffset", 0))
        body: dict[str, Any] = {"type": "FeatureCollection", "features": pages[index]}
        if index < len(pages) - 1:
            body["properties"] = {"exceededTransferLimit": True}
        return _answer(body)

    served = mock.MagicMock(side_effect=get)
    monkeypatch.setattr("uk_open_data._http.requests.get", served)
    return served


@pytest.fixture(autouse=True)
def read_afresh() -> Iterator[None]:
    """Forget the classes read by another test."""
    clear_caches()
    yield
    clear_caches()


def test_each_neighbourhood_has_its_class_from_every_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(monkeypatch, FIRST_PAGE, SECOND_PAGE)

    classes = nw.from_native(load_rural_urban(), eager_only=True)

    assert classes.columns == [
        "geography_code",
        "geography_name",
        "ruc_code",
        "ruc_name",
        "urban_rural",
    ]
    assert classes.rows() == [
        (
            "E01000001",
            "City of London 001A",
            "UN1",
            "Urban: Nearer to a major town or city",
            "Urban",
        ),
        (
            "E01019000",
            "Eden 001A",
            "RSF1",
            "Smaller rural: Further from a major town or city",
            "Rural",
        ),
        (
            "W01000001",
            "Isle of Anglesey 001A",
            "RLN1",
            "Larger rural: Nearer to a major town or city",
            "Rural",
        ),
        (
            "W01001444",
            "Blaenau Gwent 005B",
            "UF1",
            "Urban: Further from a major town or city",
            "Urban",
        ),
    ]


@pytest.mark.parametrize(
    "pages",
    [
        pytest.param(
            [[_feature("E01000001", "A", "UN2", "Urban: Somewhere new", "Urban")]],
            id="a new class",
        ),
        pytest.param(
            [
                [
                    _feature(
                        "E01000001",
                        "A",
                        "UN1",
                        "Urban: Nearer to a major town or city",
                        "Rural",
                    )
                ]
            ],
            id="an urban class flagged rural",
        ),
        pytest.param([[]], id="no neighbourhoods"),
    ],
)
def test_a_changed_table_says_which_source_changed(
    monkeypatch: pytest.MonkeyPatch, pages: list[list[dict[str, Any]]]
) -> None:
    _serve(monkeypatch, *pages)

    with pytest.raises(ValueError, match="ONS Rural Urban Classification"):
        load_rural_urban()


def test_the_classes_are_held_until_caches_are_cleared(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    served = _serve(monkeypatch, FIRST_PAGE, SECOND_PAGE)
    load_rural_urban()
    asked = served.call_count

    load_rural_urban()
    assert served.call_count == asked

    clear_caches()
    load_rural_urban()
    assert served.call_count == 2 * asked


def test_a_kept_copy_is_read_without_the_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(monkeypatch, FIRST_PAGE, SECOND_PAGE)
    download_rural_urban()
    clear_caches()
    down = mock.MagicMock(side_effect=requests.ConnectionError("no network"))
    monkeypatch.setattr("uk_open_data._http.requests.get", down)

    classes = nw.from_native(load_rural_urban(), eager_only=True)

    down.assert_not_called()
    assert classes["geography_code"].to_list() == [
        "E01000001",
        "E01019000",
        "W01000001",
        "W01001444",
    ]
    assert classes["ruc_code"].to_list() == ["UN1", "RSF1", "RLN1", "UF1"]
    note = kept_rural_urban_note()
    assert note is not None
    assert note.startswith("fetched from the ONS Open Geography Portal on ")
