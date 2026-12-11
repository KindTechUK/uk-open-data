"""The Home Office's asylum support figures by council, read from gov.uk.

The page and the workbook are replaced with small invented ones, so no test
uses the network.
"""

from datetime import date
from typing import Any
from unittest.mock import MagicMock

import narwhals as nw
import pytest
from need_fakes import serve_gov_uk
from spreadsheets import ods

from uk_open_data.analyses import clear_caches
from uk_open_data.asylum import api, load_asylum_support

SUPPORT_FILE = (
    "https://assets.publishing.service.gov.uk/media/a/support-la-sep-2026.xlsx"
)
# The page also lists support without councils, and resettlement by council.
ATTACHMENTS = [
    {
        "title": (
            "Asylum seekers in receipt of Home Office support detailed datasets, "
            "year ending September 2026"
        ),
        "url": "https://assets.publishing.service.gov.uk/media/b/support-sep-2026.xlsx",
    },
    {
        "title": (
            "Resettlement by local authority detailed datasets, year ending "
            "September 2026"
        ),
        "url": "https://assets.publishing.service.gov.uk/media/c/resettlement.xlsx",
    },
    {
        "title": (
            "Asylum seekers in receipt of Home Office support by local authority "
            "detailed datasets, year ending September 2026"
        ),
        "url": SUPPORT_FILE,
    },
]
HEADER = [
    "Date (as at...)",
    "Support Type",
    "UK Region / Nation",
    "Local Authority",
    "LAD Code",
    "Accommodation Type",
    "People",
]
NO_COUNCIL = "N/A - Section 4 (pre-2018)"
# Invented counts, on three dates. Section 4 support before 2018 has no council.
ROWS = [
    ["31 Mar 2017", "Section 4", NO_COUNCIL, NO_COUNCIL, NO_COUNCIL, "Dispersal", 4000],
    ["30 Jun 2026", "Section 95", "London", "Lewisham", "E09000023", "Dispersal", 300],
    ["30 Sep 2026", "Section 95", "London", "Lewisham", "E09000023", "Dispersal", 320],
    ["30 Sep 2026", "Section 95", "London", "Lewisham", "E09000023", "Subsistence", 80],
    ["30 Sep 2026", "Section 98", "London", "Lewisham", "E09000023", "Hotel", 100],
    [
        "30 Sep 2026",
        "Section 95",
        "Scotland",
        "Glasgow City",
        "S12000049",
        "Dispersal",
        30,
    ],
]
COLUMNS = [
    "geography_code",
    "geography_name",
    "date",
    "support_type",
    "accommodation_type",
    "people",
]


def _workbook(rows: list[list[Any]] = ROWS, header: list[str] = HEADER) -> bytes:
    """The workbook, with its dataset sheet below a title, beside its pivot table."""
    title = "Asy_D11: Asylum seekers in receipt of Home Office support - dataset"
    return ods(
        {"Asy_D11": [["Asy_D11 pivot table"]], "Data_Asy_D11": [[title], header, *rows]}
    )


def _serve(
    monkeypatch: pytest.MonkeyPatch,
    workbook: bytes | None = None,
    attachments: list[dict[str, str]] = ATTACHMENTS,
) -> MagicMock:
    """Answer for the page through the content API, and for its workbook."""
    pages = {api.CONTENT_API_URL: {"details": {"attachments": attachments}}}
    files = {SUPPORT_FILE: _workbook() if workbook is None else workbook}
    return serve_gov_uk(monkeypatch, pages, files)


def _read(quarter: str) -> list[dict[str, Any]]:
    """The rows the loader gives for a quarter."""
    return nw.from_native(load_asylum_support(quarter), eager_only=True).rows(
        named=True
    )


@pytest.fixture(autouse=True)
def fetched_afresh() -> None:
    """Forget the figures read by another test."""
    clear_caches()


def test_the_latest_quarter_is_read_from_the_councils_workbook(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gov_uk = _serve(monkeypatch)

    rows = _read("latest")

    assert list(rows[0]) == COLUMNS
    assert rows == [
        {
            "geography_code": "E09000023",
            "geography_name": "Lewisham",
            "date": "30 Sep 2026",
            "support_type": "Section 95",
            "accommodation_type": "Dispersal",
            "people": 320,
        },
        {
            "geography_code": "E09000023",
            "geography_name": "Lewisham",
            "date": "30 Sep 2026",
            "support_type": "Section 95",
            "accommodation_type": "Subsistence",
            "people": 80,
        },
        {
            "geography_code": "E09000023",
            "geography_name": "Lewisham",
            "date": "30 Sep 2026",
            "support_type": "Section 98",
            "accommodation_type": "Hotel",
            "people": 100,
        },
        {
            "geography_code": "S12000049",
            "geography_name": "Glasgow City",
            "date": "30 Sep 2026",
            "support_type": "Section 95",
            "accommodation_type": "Dispersal",
            "people": 30,
        },
    ]
    assert [call.args[0] for call in gov_uk.call_args_list] == [
        api.CONTENT_API_URL,
        SUPPORT_FILE,
    ]


def test_a_quarter_is_named_by_the_date_it_ends(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(monkeypatch)

    rows = _read(" 30 jun  2026 ")

    assert [(row["date"], row["people"]) for row in rows] == [("30 Jun 2026", 300)]


def test_every_quarter_is_read_and_early_section_4_support_has_no_council(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(monkeypatch)

    table = nw.from_native(load_asylum_support("all"), eager_only=True)

    assert table["date"].to_list() == [
        "31 Mar 2017",
        "30 Jun 2026",
        "30 Sep 2026",
        "30 Sep 2026",
        "30 Sep 2026",
        "30 Sep 2026",
    ]
    no_council = table.filter(nw.col("geography_code").is_null())
    assert no_council["date"].to_list() == ["31 Mar 2017"]
    assert no_council["geography_name"].is_null().to_list() == [True]
    assert no_council["people"].to_list() == [4000]


def test_dates_kept_as_spreadsheet_dates_read_as_the_home_office_writes_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    as_dates = [[date(2026, 9, 30), *row[1:]] for row in ROWS[2:]]
    _serve(monkeypatch, _workbook(as_dates))

    assert {row["date"] for row in _read("latest")} == {"30 Sep 2026"}


def test_a_note_below_the_figures_is_left_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(monkeypatch, _workbook([*ROWS, ["Source: Home Office, Asy_D11"]]))

    assert len(_read("all")) == len(ROWS)


def test_a_listed_workbook_without_an_address_is_passed_over(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(monkeypatch, attachments=[{"title": ATTACHMENTS[2]["title"]}, *ATTACHMENTS])

    assert {row["date"] for row in _read("latest")} == {"30 Sep 2026"}


def test_a_quarter_the_tables_do_not_hold_says_which_they_do(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(monkeypatch)

    with pytest.raises(ValueError, match="run from 31 Mar 2017 to 30 Sep 2026"):
        load_asylum_support("31 Dec 2010")


def test_a_quarter_that_is_not_a_date_is_refused_before_anything_is_fetched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gov_uk = _serve(monkeypatch)

    with pytest.raises(ValueError, match="'latest', 'all', or the date a quarter"):
        load_asylum_support("last quarter")
    assert gov_uk.call_count == 0


def test_the_quarter_must_be_named() -> None:
    with pytest.raises(TypeError):
        load_asylum_support()  # type: ignore[call-arg]


@pytest.mark.parametrize(
    ("attachments", "workbook", "what"),
    [
        (ATTACHMENTS[:2], None, "lists no 'Asylum seekers in receipt"),
        (ATTACHMENTS, ods({"Asy_D11": [["pivot"]]}), "sheet Data_Asy_D11"),
        (ATTACHMENTS, _workbook(header=HEADER[:4] + HEADER[5:]), "no column 'LAD"),
    ],
)
def test_a_changed_layout_says_which_source_changed(
    monkeypatch: pytest.MonkeyPatch,
    attachments: list[dict[str, str]],
    workbook: bytes | None,
    what: str,
) -> None:
    _serve(monkeypatch, workbook, attachments)

    with pytest.raises(ValueError, match="Home Office's asylum support") as caught:
        load_asylum_support("latest")
    assert what in str(caught.value)
    assert "may have moved or changed" in str(caught.value)


def test_the_workbook_is_fetched_once_until_caches_are_cleared(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gov_uk = _serve(monkeypatch)

    load_asylum_support("latest")
    load_asylum_support("all")
    fetched_once = gov_uk.call_count
    clear_caches()
    load_asylum_support("latest")

    assert fetched_once == 2
    assert gov_uk.call_count == 4
