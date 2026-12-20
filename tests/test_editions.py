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
# The file of the edition _search("May 2099") lists.
NEWER_LOOKUP_FILE = f"{_editions.PORTAL_ITEMS}/item-May-2099/data"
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


def _lookup_file(*council_codes: str, unplaced: str = "") -> bytes:
    """An edition's file: a zip holding a CSV with a postcode in each council.

    Each postcode is in a neighbourhood of its council's nation, such as
    S01000001 for a Scottish council.

    Args:
        unplaced: A council code given to a postcode with no neighbourhood, as
            ONS gives a pseudo code to a postcode it cannot place.
    """
    rows = ["pcd7,lsoa21cd,ladcd"] + [
        f"ZZ{number}AA,{code[0]}01000001,{code}"
        for number, code in enumerate(council_codes, start=10)
    ]
    if unplaced:
        rows.append(f"ZZ99ZZ,E99999999,{unplaced}")
    file = io.BytesIO()
    with zipfile.ZipFile(file, "w") as archive:
        archive.writestr("lookup.csv", "\n".join(rows) + "\n")
    return file.getvalue()


def _found_on_govuk(*titles_and_paths: tuple[str, str]) -> dict[str, Any]:
    """gov.uk's search, finding these pages."""
    return {
        "results": [{"title": title, "link": path} for title, path in titles_and_paths]
    }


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
    _editions.GOVUK_SEARCH: _found_on_govuk(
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
        "<a>Welsh Index of Multiple Deprivation 2025</a>"
        "<a>Welsh Index of Multiple Deprivation 2025: deprivation relating to "
        "children</a>"
    ),
    _editions.SCOTLAND_INDEX_SEARCH: (
        "<a>Scottish Index of Multiple Deprivation 2020</a>"
        "<a>Scottish Index of Multiple Deprivation 2016</a>"
    ),
    _editions.NORTHERN_IRELAND_INDEX_PAGE: (
        "<a>Northern Ireland Multiple Deprivation Measure 2017 (NIMDM2017)</a>"
        "<a>Northern Ireland Multiple Deprivation Measure 2010 (NIMDM2010)</a>"
    ),
}


def _serve(
    monkeypatch: pytest.MonkeyPatch, changed: dict[str, Any] | None = None
) -> mock.MagicMock:
    """Answer as the publishers do, with some answers changed by address.

    Args:
        changed: Answers in place of the current ones, by address. A dict is
            JSON, a str is a page, bytes are a file and an exception is raised.
    """
    answers = CURRENT | (changed or {})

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
        {
            _editions.PORTAL_SEARCH: _search("May 2099", PINNED_LOOKUP),
            NEWER_LOOKUP_FILE: _lookup_file("E09000023", "W06000015", "S12000099"),
        },
    )

    assert _newer("ons-postcode-lookup") == Newer(
        dataset="ons-postcode-lookup",
        pinned=PINNED_LOOKUP,
        found="May 2099",
        url="https://www.arcgis.com/home/item.html?id=item-May-2099",
        change=(
            "The steps in [How is the postcode table refreshed?](https://github.com/"
            "KindTechUK/uk-open-data/blob/main/DEVELOPERS.md"
            "#how-is-the-postcode-table-refreshed)"
        ),
        note="Every council code in it is one the package knows.",
    )


@pytest.mark.parametrize(
    ("file", "note"),
    [
        pytest.param(
            _lookup_file("E09000023", "E06000099", "W06000099"),
            "New council codes: E06000099, W06000099. Councils were reorganised, "
            "so moving to this edition also moves CODES_YEAR, the maps' outlines "
            "and the workspace: a release of its own.",
            id="new codes",
        ),
        pytest.param(
            _lookup_file("E09000023", unplaced="E99999999"),
            "Every council code in it is one the package knows.",
            id="a postcode with no neighbourhood",
        ),
        pytest.param(
            _lookup_file(unplaced="E99999999"),
            "Its council codes could not be checked (ValueError: The lookup "
            "places no postcode in England or Wales.), so check them before "
            "moving to it.",
            id="no postcode placed",
        ),
        pytest.param(
            requests.Timeout("the portal took too long"),
            "Its council codes could not be checked (Timeout: the publisher "
            "could not be reached), so check them before moving to it.",
            id="its file cannot be read",
        ),
    ],
)
def test_a_newer_postcode_lookups_council_codes_are_noted(
    monkeypatch: pytest.MonkeyPatch, file: bytes | Exception, note: str
) -> None:
    _serve(
        monkeypatch,
        {_editions.PORTAL_SEARCH: _search("May 2099"), NEWER_LOOKUP_FILE: file},
    )

    found = _newer("ons-postcode-lookup")

    assert found is not None
    assert (found.found, found.note) == ("May 2099", note)


def test_the_newest_item_of_an_edition_is_the_one_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The portal lists the newest first: a corrected item before the first.
    answer = {
        "results": [
            {"id": "corrected", "title": LOOKUP.format("May 2099")},
            {"id": "first", "title": LOOKUP.format("May 2099")},
            {"id": "odd", "title": LOOKUP.format("Sept 2099")},
        ]
    }
    _serve(
        monkeypatch,
        {
            _editions.PORTAL_SEARCH: answer,
            f"{_editions.PORTAL_ITEMS}/corrected/data": _lookup_file("E09000023"),
        },
    )

    found = _newer("ons-postcode-lookup")

    assert found is not None
    assert found.url == "https://www.arcgis.com/home/item.html?id=corrected"


def test_an_older_postcode_lookup_is_not_newer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(monkeypatch, {_editions.PORTAL_SEARCH: _search("February 2020")})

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
    _serve(monkeypatch, {_editions.PORTAL_SEARCH: answer})

    assert "may have renamed the lookup" in _unchecked("ons-postcode-lookup")


# --- gov.uk ----------------------------------------------------------------


def test_newer_fuel_poverty_data_is_found_by_searching_gov_uk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # DESNZ's collection does not always list its latest release, so gov.uk's
    # search is asked instead: here the collection would not list it at all.
    newer = ("Sub-regional fuel poverty data 2099 (2097 data)", "/government/x")
    _serve(
        monkeypatch,
        {_editions.GOVUK_SEARCH: _found_on_govuk(newer, PINNED_FUEL_POVERTY)},
    )

    assert _newer("desnz-fuel-poverty") == Newer(
        dataset="desnz-fuel-poverty",
        pinned="Sub-regional fuel poverty data 2026 (2024 data)",
        found="Sub-regional fuel poverty data 2099 (2097 data)",
        url="https://www.gov.uk/government/x",
        change="`RELEASE_PAGE` in fuel_poverty/api.py",
    )


def test_fuel_poverty_data_is_not_checked_when_the_search_misses_the_pin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Without the pinned release there is nothing to compare: the older
    # release found is not newer.
    older = ("Sub-regional fuel poverty data 2025 (2023 data)", "/older")
    _serve(monkeypatch, {_editions.GOVUK_SEARCH: _found_on_govuk(older)})

    assert "does not list the pinned release" in _unchecked("desnz-fuel-poverty")


@pytest.mark.parametrize(
    "files",
    [
        pytest.param(
            _files(
                ("Connectivity metrics 2025", CONNECTIVITY_2025_URL),
                ("Connectivity metrics: data dictionary", "https://assets/dict.ods"),
            ),
            id="a data dictionary beside it",
        ),
        pytest.param(
            _files(
                ("Connectivity metrics 2025", CONNECTIVITY_2025_URL),
                ("Connectivity metrics 2025", "https://assets/metrics_2025.csv"),
            ),
            id="the same title as CSV",
        ),
    ],
)
def test_another_file_of_the_same_connectivity_edition_is_not_newer(
    monkeypatch: pytest.MonkeyPatch, files: dict[str, Any]
) -> None:
    _serve(monkeypatch, {CONNECTIVITY: files})

    assert _newer("dft-connectivity-2025") is None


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
        pytest.param(
            _files(
                ("Connectivity metrics 2025", CONNECTIVITY_2025_URL),
                ("Connectivity metrics 2098", "https://assets/metrics_2098.ods"),
                ("Connectivity metrics 2099", "https://assets/metrics_2099.ods"),
            ),
            id="the latest listed after another",
        ),
    ],
)
def test_a_new_connectivity_file_is_found(
    monkeypatch: pytest.MonkeyPatch, files: dict[str, Any]
) -> None:
    _serve(monkeypatch, {CONNECTIVITY: files})

    found = _newer("dft-connectivity-2025")

    assert found is not None
    assert (found.pinned, found.found, found.url) == (
        "connectivity_metrics_2025.ods",
        "Connectivity metrics 2099",
        "https://assets/metrics_2099.ods",
    )


def test_a_revised_connectivity_file_in_the_pins_place_is_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    revised = "https://assets/connectivity_metrics_2025_v2.ods"
    _serve(
        monkeypatch,
        {
            CONNECTIVITY: _files(
                ("Connectivity metrics: data dictionary", "https://assets/dict.ods"),
                ("Connectivity metrics 2025", revised),
            )
        },
    )

    found = _newer("dft-connectivity-2025")

    assert found is not None
    assert (found.found, found.url) == ("Connectivity metrics 2025", revised)


def test_a_connectivity_pin_gone_with_no_edition_in_its_place_is_not_checked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dictionary = ("Connectivity metrics: data dictionary", "https://assets/dict.ods")
    _serve(monkeypatch, {CONNECTIVITY: _files(dictionary)})

    assert "no longer has the pinned file" in _unchecked("dft-connectivity-2025")


def test_a_revised_file_7_of_the_english_index_is_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    revised = "https://assets/File_7_IoD2025_v2.csv"
    _serve(
        monkeypatch,
        {ENGLISH_INDEX_2025: _files(("File 7: All ranks, revised", revised))},
    )

    assert _newer("iod-2025") == Newer(
        dataset="iod-2025",
        pinned="2025, File 7 as the package reads it",
        found="2025, File 7 revised",
        url=revised,
        change="`ENGLAND_IMD_2025_URL` in imd/api.py",
    )


def test_file_7_in_another_format_is_not_a_revision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(
        monkeypatch,
        {
            ENGLISH_INDEX_2025: _files(
                ("File 7: All ranks, scores, deciles", "https://assets/File_7.xlsx"),
                ("File 7: All ranks, scores, deciles", ENGLAND_IMD_2025_URL),
            )
        },
    )

    assert _newer("iod-2025") is None


def test_a_newer_english_index_is_found(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(
        monkeypatch,
        {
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


# The page each index's publisher names its editions on.
INDEX_PAGES = {
    "wimd-2025": _editions.WALES_INDEX_PAGE,
    "simd-2020": _editions.SCOTLAND_INDEX_SEARCH,
    "nimdm-2017": _editions.NORTHERN_IRELAND_INDEX_PAGE,
}


@pytest.mark.parametrize(
    ("dataset", "newer", "found"),
    [
        (
            "wimd-2025",
            "Welsh Index of Multiple Deprivation 2099",
            "Welsh Index of Multiple Deprivation 2099",
        ),
        (
            "simd-2020",
            "scottish index of multiple deprivation 2099",
            "Scottish Index of Multiple Deprivation 2099",
        ),
        (
            "nimdm-2017",
            "Northern Ireland Multiple Deprivation Measure 2099",
            "Northern Ireland Multiple Deprivation Measure 2099",
        ),
    ],
)
def test_a_newer_index_named_on_its_publishers_page_is_found(
    monkeypatch: pytest.MonkeyPatch, dataset: str, newer: str, found: str
) -> None:
    page = INDEX_PAGES[dataset]
    _serve(monkeypatch, {page: f"{CURRENT[page]}<a>{newer}</a>"})

    edition = _newer(dataset)

    assert edition is not None
    assert (edition.found, edition.url) == (found, page)


@pytest.mark.parametrize(
    ("dataset", "mention"),
    [
        (
            "wimd-2025",
            "<p>Welsh Index of Multiple Deprivation 2099 will be published in "
            "the autumn.</p>",
        ),
        (
            "simd-2020",
            "<a>Scottish Index of Multiple Deprivation 2099: development update</a>",
        ),
        (
            "nimdm-2017",
            "<a>Northern Ireland Multiple Deprivation Measure 2099: Consultation</a>",
        ),
    ],
)
def test_a_later_year_only_mentioned_on_a_page_is_not_newer(
    monkeypatch: pytest.MonkeyPatch, dataset: str, mention: str
) -> None:
    page = INDEX_PAGES[dataset]
    _serve(monkeypatch, {page: f"{CURRENT[page]}{mention}"})

    assert _newer(dataset) is None


@pytest.mark.parametrize("dataset", INDEX_PAGES)
def test_a_page_that_names_no_edition_is_not_checked(
    monkeypatch: pytest.MonkeyPatch, dataset: str
) -> None:
    _serve(monkeypatch, {INDEX_PAGES[dataset]: "<p>This page has moved.</p>"})

    assert "names no edition" in _unchecked(dataset)


# --- the report ------------------------------------------------------------


def test_a_watch_that_fails_leaves_the_others_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(
        monkeypatch,
        {
            CONNECTIVITY: requests.ConnectionError(
                "HTTPSConnectionPool(host='www.gov.uk', port=443): Max retries "
                "exceeded (Caused by NewConnectionError('<urllib3.connection."
                "HTTPSConnection object at 0x7f3a2c1d>: Failed to resolve'))"
            ),
            _editions.NORTHERN_IRELAND_INDEX_PAGE: (
                "<a>Northern Ireland Multiple Deprivation Measure 2099</a>"
            ),
        },
    )

    newer, unchecked = newer_editions()

    assert [edition.dataset for edition in newer] == ["nimdm-2017"]
    assert unchecked == {
        "dft-connectivity-2025": "ConnectionError: the publisher could not be reached"
    }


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
