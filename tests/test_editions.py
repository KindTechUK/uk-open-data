"""Tests for the weekly check of pinned datasets against newer editions.

Every publisher is faked. By default each lists the edition the package pins,
so nothing is newer, and each test changes one publisher's list. Newer editions
are set far ahead, in 2099, so the tests hold when the package's pins move.
"""

import io
import zipfile
from typing import Any
from unittest import mock

import pytest
import requests

from uk_open_data import _editions
from uk_open_data._editions import Newer, newer_editions, report
from uk_open_data._govuk import content_url
from uk_open_data.analyses import list_datasets
from uk_open_data.connectivity.api import CONNECTIVITY_2025_URL, CONNECTIVITY_PAGE
from uk_open_data.fuel_poverty.api import RELEASE_PAGE
from uk_open_data.imd.api import ENGLAND_IMD_2025_URL
from uk_open_data.postcodes.offline import PUBLISHED_TABLE, SOURCE_NAME

# The postcode lookup's title, with an edition in brackets before "Lookup".
LOOKUP = SOURCE_NAME.replace(" Lookup in the UK", " ({}) Lookup in the UK")
PINNED_LOOKUP = (PUBLISHED_TABLE or {})["edition"]
FUEL_POVERTY = content_url(_editions.FUEL_POVERTY_COLLECTION)
ENGLISH_INDICES = content_url(_editions.ENGLISH_INDEX_COLLECTION)
ENGLISH_INDEX_2025 = content_url(_editions.ENGLISH_INDEX_2025_PAGE)
CONNECTIVITY = content_url(CONNECTIVITY_PAGE)


def _search(*editions: str) -> dict[str, Any]:
    """The Open Geography Portal's answer listing these editions of the lookup."""
    return {
        "results": [
            {"id": f"item-{edition.replace(' ', '-')}", "title": LOOKUP.format(edition)}
            for edition in editions
        ]
    }


def _lookup_file(*council_codes: str) -> bytes:
    """An edition's file: a zip holding a CSV with a postcode in each council."""
    rows = ["pcd7,lsoa21cd,ladcd"] + [
        f"ZZ{number}AA,E01000001,{code}"
        for number, code in enumerate(council_codes, start=10)
    ]
    file = io.BytesIO()
    with zipfile.ZipFile(file, "w") as archive:
        archive.writestr("lookup.csv", "\n".join(rows) + "\n")
    return file.getvalue()


def _documents(*titles_and_paths: tuple[str, str]) -> dict[str, Any]:
    """A gov.uk collection listing these documents."""
    return {
        "links": {
            "documents": [
                {"title": title, "base_path": path} for title, path in titles_and_paths
            ]
        }
    }


def _files(*titles_and_urls: tuple[str, str]) -> dict[str, Any]:
    """A gov.uk page with these files attached."""
    return {
        "details": {
            "attachments": [
                {"title": title, "url": url} for title, url in titles_and_urls
            ]
        }
    }


PINNED_FUEL_POVERTY = (
    "Sub-regional fuel poverty data 2026 (2024 data)",
    RELEASE_PAGE.removeprefix("https://www.gov.uk"),
)
CURRENT: dict[str, Any] = {
    _editions.PORTAL_SEARCH: _search(PINNED_LOOKUP, "May 2020"),
    FUEL_POVERTY: _documents(
        PINNED_FUEL_POVERTY,
        ("Sub-regional fuel poverty report 2026 (2024 data)", "/report"),
        ("Sub-regional fuel poverty data 2025 (2023 data)", "/older"),
    ),
    CONNECTIVITY: _files(
        ("Transport connectivity metric", "/guidance"),
        ("Connectivity metrics 2025", CONNECTIVITY_2025_URL),
    ),
    ENGLISH_INDICES: _documents(
        ("English indices of deprivation 2025", "/statistics/iod-2025"),
        ("English indices of deprivation 2025: research report", "/research"),
        ("English indices of deprivation 2019", "/statistics/iod-2019"),
    ),
    ENGLISH_INDEX_2025: _files(
        ("File 1: Index of Multiple Deprivation", "https://assets/File_1.xlsx"),
        ("File 7: All ranks, scores, deciles", ENGLAND_IMD_2025_URL),
    ),
    _editions.WALES_INDEX_PAGE: (
        "<p>Welsh Index of Multiple Deprivation 2025</p>"
        "<p>Welsh Index of Multiple Deprivation 2019</p>"
    ),
    _editions.SCOTLAND_INDEX_SEARCH: (
        "<li>Scottish Index of Multiple Deprivation 2020</li>"
        "<li>Scottish Index of Multiple Deprivation 2016</li>"
    ),
    _editions.NORTHERN_IRELAND_INDEX_PAGE: (
        "<p>Northern Ireland Multiple Deprivation Measure 2017</p>"
    ),
}


def _serve(monkeypatch: pytest.MonkeyPatch, **changed: Any) -> mock.MagicMock:
    """Answer as the publishers do, with some answers changed by address.

    Args:
        changed: Answers in place of the current ones, keyed by a name in
            :data:`CURRENT`'s place: give them with ``_serve(mp, **{url: x})``.
            A dict is JSON, a str is a page and bytes are a file.
    """
    answers = {**CURRENT, **changed}

    def get(url: str, **_: Any) -> mock.MagicMock:
        if url not in answers:
            raise requests.ConnectionError(f"not faked: {url}")
        answer = answers[url]
        if isinstance(answer, Exception):
            raise answer
        reply = mock.MagicMock(status_code=200)
        reply.json.return_value = answer
        reply.text = answer if isinstance(answer, str) else ""
        reply.content = answer if isinstance(answer, bytes) else b""
        return reply

    served = mock.MagicMock(side_effect=get)
    monkeypatch.setattr("uk_open_data._http.requests.get", served)
    return served


def _newer(dataset: str) -> Newer | None:
    """The newer edition found for one dataset, or None."""
    newer, unchecked = newer_editions()
    assert dataset not in unchecked, unchecked[dataset]
    return next((edition for edition in newer if edition.dataset == dataset), None)


def _unchecked(dataset: str) -> str:
    """Why one dataset could not be checked."""
    _, unchecked = newer_editions()
    return unchecked[dataset]


def test_nothing_is_reported_when_every_pin_is_the_newest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    served = _serve(monkeypatch)

    newer, unchecked = newer_editions()

    assert (newer, unchecked) == ([], {})
    assert report(newer, unchecked) == ""
    # The lookup's file is only fetched for a newer edition.
    assert not any("/data" in call.args[0] for call in served.call_args_list)


# --- the postcode lookup ---------------------------------------------------


def test_a_newer_postcode_lookup_is_found_with_its_council_codes_checked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(
        monkeypatch,
        **{
            _editions.PORTAL_SEARCH: _search("May 2099", PINNED_LOOKUP),
            f"{_editions.PORTAL_ITEMS}/item-May-2099/data": _lookup_file(
                "E09000023", "W06000015", "S12000099"
            ),
        },
    )

    assert _newer("ons-postcode-lookup") == Newer(
        dataset="ons-postcode-lookup",
        pinned=PINNED_LOOKUP,
        found="May 2099",
        url="https://www.arcgis.com/home/item.html?id=item-May-2099",
        change=(
            "Build a postcode table from it, and pin it in `PUBLISHED_TABLE` in "
            "postcodes/offline.py"
        ),
    )


def test_new_council_codes_in_a_newer_postcode_lookup_are_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(
        monkeypatch,
        **{
            _editions.PORTAL_SEARCH: _search("May 2099"),
            f"{_editions.PORTAL_ITEMS}/item-May-2099/data": _lookup_file(
                "E09000023", "E06000099", "W06000099"
            ),
        },
    )

    found = _newer("ons-postcode-lookup")

    assert found is not None
    assert found.note == (
        "New council codes: E06000099, W06000099. Councils were reorganised, so "
        "moving to this edition also moves CODES_YEAR, the maps' outlines and "
        "the workspace: a release of its own."
    )


def test_an_older_postcode_lookup_is_not_newer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(monkeypatch, **{_editions.PORTAL_SEARCH: _search("February 2020")})

    assert _newer("ons-postcode-lookup") is None


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param({"results": []}, id="nothing found"),
        pytest.param(
            {"results": [{"id": "x", "title": "Postcode to Somewhere (May 2099)"}]},
            id="only other titles",
        ),
    ],
)
def test_a_postcode_lookup_not_found_by_its_title_may_have_been_renamed(
    monkeypatch: pytest.MonkeyPatch, answer: dict[str, Any]
) -> None:
    _serve(monkeypatch, **{_editions.PORTAL_SEARCH: answer})

    assert "may have renamed the lookup" in _unchecked("ons-postcode-lookup")


# --- gov.uk ----------------------------------------------------------------


def test_newer_fuel_poverty_data_is_found(monkeypatch: pytest.MonkeyPatch) -> None:
    newer = ("Sub-regional fuel poverty data 2099 (2097 data)", "/government/x")
    _serve(monkeypatch, **{FUEL_POVERTY: _documents(newer, PINNED_FUEL_POVERTY)})

    assert _newer("desnz-fuel-poverty") == Newer(
        dataset="desnz-fuel-poverty",
        pinned="Sub-regional fuel poverty data 2026 (2024 data)",
        found="Sub-regional fuel poverty data 2099 (2097 data)",
        url="https://www.gov.uk/government/x",
        change="`RELEASE_PAGE` in fuel_poverty/api.py",
    )


@pytest.mark.parametrize(
    "files",
    [
        pytest.param(
            _files(
                ("Connectivity metrics 2025", CONNECTIVITY_2025_URL),
                ("Connectivity metrics 2099", "https://assets/metrics_2099.ods"),
            ),
            id="a new file beside it",
        ),
        pytest.param(
            _files(("Connectivity metrics 2099", "https://assets/metrics_2099.ods")),
            id="a new file in its place",
        ),
    ],
)
def test_a_new_connectivity_file_is_found(
    monkeypatch: pytest.MonkeyPatch, files: dict[str, Any]
) -> None:
    _serve(monkeypatch, **{CONNECTIVITY: files})

    found = _newer("dft-connectivity-2025")

    assert found is not None
    assert (found.pinned, found.found, found.url) == (
        "connectivity_metrics_2025.ods",
        "Connectivity metrics 2099",
        "https://assets/metrics_2099.ods",
    )


def test_a_revised_file_7_of_the_english_index_is_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    revised = "https://assets/File_7_IoD2025_v2.csv"
    _serve(
        monkeypatch,
        **{ENGLISH_INDEX_2025: _files(("File 7: All ranks, revised", revised))},
    )

    assert _newer("iod-2025") == Newer(
        dataset="iod-2025",
        pinned="2025, File 7 as the package reads it",
        found="2025, File 7 revised",
        url=revised,
        change="`ENGLAND_IMD_2025_URL` in imd/api.py",
    )


def test_a_newer_english_index_is_found(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(
        monkeypatch,
        **{
            ENGLISH_INDICES: _documents(
                ("English indices of deprivation 2099", "/statistics/iod-2099"),
                ("English indices of deprivation 2025", "/statistics/iod-2025"),
            )
        },
    )

    found = _newer("iod-2025")

    assert found is not None
    assert (found.found, found.url) == (
        "English indices of deprivation 2099",
        "https://www.gov.uk/statistics/iod-2099",
    )


# --- indices published every few years -------------------------------------


@pytest.mark.parametrize(
    ("dataset", "page", "newer", "found"),
    [
        (
            "wimd-2025",
            _editions.WALES_INDEX_PAGE,
            "Welsh Index of Multiple Deprivation 2099",
            "Welsh Index of Multiple Deprivation 2099",
        ),
        (
            "simd-2020",
            _editions.SCOTLAND_INDEX_SEARCH,
            "scottish index of multiple deprivation 2099",
            "Scottish Index of Multiple Deprivation 2099",
        ),
        (
            "nimdm-2017",
            _editions.NORTHERN_IRELAND_INDEX_PAGE,
            "Northern Ireland Multiple Deprivation Measure 2099",
            "Northern Ireland Multiple Deprivation Measure 2099",
        ),
    ],
)
def test_a_newer_index_named_on_its_publishers_page_is_found(
    monkeypatch: pytest.MonkeyPatch, dataset: str, page: str, newer: str, found: str
) -> None:
    _serve(monkeypatch, **{page: f"{CURRENT[page]}<a>{newer}</a>"})

    edition = _newer(dataset)

    assert edition is not None
    assert (edition.found, edition.url) == (found, page)


@pytest.mark.parametrize(
    ("dataset", "page"),
    [
        ("wimd-2025", _editions.WALES_INDEX_PAGE),
        ("simd-2020", _editions.SCOTLAND_INDEX_SEARCH),
        ("nimdm-2017", _editions.NORTHERN_IRELAND_INDEX_PAGE),
    ],
)
def test_a_page_that_names_no_edition_is_not_checked(
    monkeypatch: pytest.MonkeyPatch, dataset: str, page: str
) -> None:
    _serve(monkeypatch, **{page: "<p>This page has moved.</p>"})

    assert "names no edition" in _unchecked(dataset)


# --- the report ------------------------------------------------------------


def test_a_watch_that_fails_leaves_the_others_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(
        monkeypatch,
        **{
            CONNECTIVITY: requests.ConnectionError("gov.uk is down"),
            _editions.NORTHERN_IRELAND_INDEX_PAGE: (
                "<p>Northern Ireland Multiple Deprivation Measure 2099</p>"
            ),
        },
    )

    newer, unchecked = newer_editions()

    assert [edition.dataset for edition in newer] == ["nimdm-2017"]
    assert unchecked == {"dft-connectivity-2025": "ConnectionError: gov.uk is down"}


def test_the_report_lists_newer_editions_and_what_was_not_checked() -> None:
    newer = [
        Newer(
            dataset="nimdm-2017",
            pinned="NIMDM 2017",
            found="NIMDM 2099",
            url="https://example/nimdm",
            change="`NI_NIMDM_2017_URL`",
            note="Read the notes first.",
        )
    ]

    written = report(newer, {"wimd-2025": "ValueError: the page has moved"})

    assert "| `nimdm-2017` | NIMDM 2017 | [NIMDM 2099](https://example/nimdm) | " in (
        written
    )
    assert "`NI_NIMDM_2017_URL` | Read the notes first. |" in written
    assert "- `wimd-2025`: ValueError: the page has moved" in written
    assert "## Not checked" in written
    assert "## Newer editions" not in report([], {"wimd-2025": "moved"})


def test_every_watch_is_of_a_listed_dataset() -> None:
    assert set(_editions.WATCHES) <= {d.source.id for d in list_datasets()}
