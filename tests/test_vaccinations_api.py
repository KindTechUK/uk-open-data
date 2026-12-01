"""Tests for the UKHSA childhood vaccinations (COVER) loader."""

from collections.abc import Iterator
from typing import Any
from unittest import mock

import narwhals as nw
import pytest
from need_fakes import serve_gov_uk
from spreadsheets import ods

from uk_open_data.vaccinations import api, clear_cache, load_vaccinations

ANNUAL_PATH = (
    "/government/statistics/"
    "cover-of-vaccination-evaluated-rapidly-cover-programme-april-2025-to-march-2026"
)
QUARTERLY_PATH = (
    "/government/statistics/"
    "cover-of-vaccination-evaluated-rapidly-cover-programme-2026-to-2027-quarterly-data"
)
ANNUAL_PAGE = f"https://www.gov.uk/api/content{ANNUAL_PATH}"
DATA_FILE = (
    "https://assets.publishing.service.gov.uk/media/a/"
    "cover-annual-data-tables-2025-to-2026.ods"
)
GP_FILE = (
    "https://assets.publishing.service.gov.uk/media/g/"
    "supplementary-GP-annual-cover-data-2025-to-2026.ods"
)
# The collection as the content API describes it: its groups name documents by
# id, and its links give each document's path.
GROUPS = [
    {"title": "COVER annual reports", "documents": ["annual-id"]},
    {"title": "COVER quarterly reports", "documents": ["quarterly-id"]},
]
DOCUMENTS = [
    {"content_id": "quarterly-id", "base_path": QUARTERLY_PATH},
    {"content_id": "annual-id", "base_path": ANNUAL_PATH},
]
TITLE = (
    "Cover of vaccination evaluated rapidly (COVER) programme: April 2025 to March 2026"
)
# The release's files: a page of commentary, the figures by GP practice, then
# the tables.
ATTACHMENTS = [
    {"url": f"{ANNUAL_PATH}/vaccination-coverage-statistics-report"},
    {"url": GP_FILE},
    {"url": DATA_FILE},
]
NOTES = [
    ["Table 5b. Completed primary immunisations in children aged 24 months"],
    ["This worksheet contains one table."],
    ["[note 18]", "City of London is included in Hackney."],
]
FIRST = ["Code", "Upper tier local authority", "Region name", "ODS code", "Note"]
VACCINES = {
    "12 months": ["DTaP/IPV/Hib/HepB", "MenB", "Rota", "PCV"],
    "24 months": ["DTaP/IPV/Hib/HepB", "MMR1", "MenB booster", "PCV booster"],
    "5 years": ["DTaP/IPV/Hib/HepB", "dTaP/IPV booster", "MMR1", "MMR2"],
}
# Invented figures for England, a region and three upper-tier councils, laid out
# as UKHSA lays them out: the children who reached the age, then those
# vaccinated with each vaccine. Sheffield has its code before April 2025.
# County Durham has a figure corrected after release, and Leicestershire one
# held back.
PLACES = [
    ["E92000001", "[z]", "England", "[z]", "[z]"],
    ["E12000004", "[z]", "East Midlands", "[z]", "[z]"],
    ["E10000018", "Leicestershire", "East Midlands", "QK1", "[note 20]"],
    ["E08000019", "Sheffield", "Yorkshire and The Humber", "QF7", "[z]"],
    ["E06000047", "County Durham", "North East", "QHM", "[z]"],
]
FIGURES = {
    "12 months": [
        [565000.0, 511000.0, 512000.0, 500000.0, 521000.0],
        [46000.0, 42000.0, 42500.0, 41500.0, 43000.0],
        [7000.0, 6600.0, 6650.0, 6500.0, 6700.0],
        [5600.0, 5200.0, 5250.0, 5100.0, 5300.0],
        [4700.0, 4500.0, 4510.0, 4400.0, 4550.0],
    ],
    "24 months": [
        [577000.0, "532,475 [note 25]", 507000.0, 501000.0, 505000.0],
        [47000.0, 44000.0, 41000.0, 40500.0, 41200.0],
        [6956.0, 6646.0, "[x]", 6400.0, 6450.0],
        [5725.0, 5338.0, 5071.0, 5000.0, 5050.0],
        [4768.0, "4,647 [note 25]", 4550.0, 4500.0, 4520.0],
    ],
    "5 years": [
        [628000.0, 584000.0, 515000.0, 579000.0, 526000.0],
        [51600.0, 49000.0, 43800.0, 48500.0, 44500.0],
        [7646.0, 7300.0, 6500.0, 7200.0, 7013.0],
        [6086.0, 5700.0, 5000.0, 5650.0, 5194.0],
        [5300.0, 5100.0, 4700.0, 5050.0, 4800.0],
    ],
}
SHEETS = {
    "12 months": "T4b_UTLA12m",
    "24 months": "T5b_UTLA24m",
    "5 years": "T6b_UTLA5y",
}


def _table(age: str, children: str | None = None, councils: int = 5) -> list[list[Any]]:
    """One table of numbers, below its title and notes."""
    cohort = children or f"Number of children aged {age}"
    header = [
        *FIRST,
        cohort,
        *(f"Number of children aged {age} vaccinated {v}" for v in VACCINES[age]),
    ]
    rows = [
        [*place, *figures] for place, figures in zip(PLACES, FIGURES[age], strict=True)
    ]
    return [*NOTES, header, *rows[:councils]]


def _workbook(**tables: list[list[Any]] | None) -> bytes:
    """The release's file, with each table as UKHSA lays it out unless given.

    A table given as None is left out.
    """
    sheets: dict[str, list[list[Any]]] = {"Contents": [["Contents"]]}
    for age, sheet in SHEETS.items():
        table = tables.get(sheet, _table(age))
        if table is not None:
            sheets[sheet] = table
    return ods(sheets)


def _serve(
    monkeypatch: pytest.MonkeyPatch,
    workbook: bytes,
    groups: list[dict[str, Any]] = GROUPS,
    attachments: list[dict[str, str]] = ATTACHMENTS,
) -> mock.MagicMock:
    """Answer for the collection and the annual release through the content API."""
    pages = {
        api.CONTENT_API_URL: {
            "details": {"collection_groups": groups},
            "links": {"documents": DOCUMENTS},
        },
        ANNUAL_PAGE: {"title": TITLE, "details": {"attachments": attachments}},
    }
    return serve_gov_uk(monkeypatch, pages, {DATA_FILE: workbook, GP_FILE: b""})


@pytest.fixture(autouse=True)
def fetched_afresh() -> Iterator[None]:
    """Forget the figures read by another test."""
    clear_cache()
    yield
    clear_cache()


def test_each_council_has_each_vaccine_at_each_age(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(monkeypatch, _workbook())

    table = nw.from_native(load_vaccinations(), eager_only=True)

    assert table.columns == [
        "geography_code",
        "geography_name",
        "year",
        "age",
        "vaccine",
        "children",
        "vaccinated",
        "not_vaccinated",
    ]
    # England and its regions are left out. Each council has 12 rows: four
    # vaccines at each of three ages.
    assert len(table) == 36
    assert set(table["geography_code"].to_list()) == {
        "E10000018",
        "E08000019",
        "E06000047",
    }
    rows = {(row[0], row[3], row[4]): row for row in table.rows()}
    assert rows["E08000019", "24 months", "MMR1"] == (
        "E08000019",
        "Sheffield",
        "April 2025 to March 2026",
        "24 months",
        "MMR1",
        5725.0,
        5071.0,
        654.0,
    )
    assert rows["E08000019", "5 years", "MMR2"][5:] == (6086.0, 5194.0, 892.0)
    # A figure corrected after release is read as its number.
    assert rows["E06000047", "24 months", "DTaP/IPV/Hib/HepB"][5:] == (
        4768.0,
        4647.0,
        121.0,
    )
    # A figure held back is missing, never zero.
    held_back = table.filter(
        nw.col("geography_code") == "E10000018",
        nw.col("age") == "24 months",
        nw.col("vaccine") == "MMR1",
    )
    assert held_back["children"].to_list() == [6956.0]
    assert held_back["vaccinated"].is_null().to_list() == [True]
    assert held_back["not_vaccinated"].is_null().to_list() == [True]


def test_the_latest_annual_release_is_found_from_the_collection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    get = _serve(monkeypatch, _workbook())

    load_vaccinations()

    # The annual release, not the quarterly one, and its tables, not the
    # figures by GP practice.
    assert [call.args[0] for call in get.call_args_list] == [
        "https://www.gov.uk/api/content/government/collections/"
        "cover-of-vaccination-evaluated-rapidly-cover-programme-statistics",
        ANNUAL_PAGE,
        DATA_FILE,
    ]


@pytest.mark.parametrize(
    ("workbook", "groups", "attachments"),
    [
        pytest.param(_workbook(), GROUPS[1:], ATTACHMENTS, id="no annual release"),
        pytest.param(_workbook(), GROUPS, ATTACHMENTS[:2], id="no file of tables"),
        pytest.param(
            _workbook(T6b_UTLA5y=None), GROUPS, ATTACHMENTS, id="no table at 5 years"
        ),
        pytest.param(
            _workbook(T5b_UTLA24m=_table("24 months", "Children aged 24 months")),
            GROUPS,
            ATTACHMENTS,
            id="children renamed",
        ),
        pytest.param(
            _workbook(
                **{sheet: _table(age, councils=2) for age, sheet in SHEETS.items()}
            ),
            GROUPS,
            ATTACHMENTS,
            id="no councils",
        ),
    ],
)
def test_a_changed_layout_says_which_source_changed(
    monkeypatch: pytest.MonkeyPatch,
    workbook: bytes,
    groups: list[dict[str, Any]],
    attachments: list[dict[str, str]],
) -> None:
    _serve(monkeypatch, workbook, groups, attachments)

    with pytest.raises(
        ValueError, match=r"UKHSA's childhood vaccination \(COVER\) statistics"
    ):
        load_vaccinations()
