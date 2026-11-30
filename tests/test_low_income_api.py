"""Tests for the DWP children in low income families loader."""

from collections.abc import Iterator
from typing import Any
from unittest import mock

import narwhals as nw
import pytest
from need_fakes import serve_gov_uk
from spreadsheets import ods

from uk_open_data.low_income import clear_cache, load_low_income

COLLECTION = (
    "https://www.gov.uk/api/content/government/collections/"
    "children-in-low-income-families-local-area-statistics"
)
LATEST_PATH = (
    "/government/statistics/children-in-low-income-families-local-area-statistics-"
    "2022-to-2025"
)
PREVIOUS_PATH = (
    "/government/statistics/children-in-low-income-families-local-area-statistics-"
    "2014-to-2024"
)
LATEST_PAGE = f"https://www.gov.uk/api/content{LATEST_PATH}"
LATEST_FILE = (
    "https://assets.publishing.service.gov.uk/media/a/"
    "children-in-low-income-families-local-area-statistics-2022-2025.ods"
)
# The collection as the content API describes it: its groups name documents by
# id, and its links give each document's path. A document can be in two groups.
GROUPS = [
    {"title": "Latest release", "documents": ["latest-id"]},
    {"title": "Previous release", "documents": ["previous-id", "consultation-id"]},
    {"title": "Consultation", "documents": ["consultation-id"]},
]
DOCUMENTS = [
    {"content_id": "previous-id", "base_path": PREVIOUS_PATH},
    {"content_id": "latest-id", "base_path": LATEST_PATH},
    {"content_id": "consultation-id", "base_path": "/government/consultations/a"},
]
# The release's files: a page of commentary, then the spreadsheet.
ATTACHMENTS = [
    {
        "title": "Children in low income families: local area statistics, "
        "financial year ending 2025",
        "url": f"{LATEST_PATH}/children-in-low-income-families-fye-2025",
    },
    {
        "title": "Children in Low Income Families: local area statistics, United "
        "Kingdom, financial years ending (FYE) 2022 to 2025",
        "url": LATEST_FILE,
    },
]
TITLE = [
    [
        "Table 7: Number and Percentage of Children (aged under 16) living in "
        "Relative low income families, Before Housing Costs Local Authority"
    ],
    ["Back to Contents"],
    ["FYE = Financial Years Ending."],
]
HEADER = [
    "Local Authority [note 2]",
    "Area Code",
    "Number of children \nFYE 2024",
    "Number of children \nFYE 2025",
    "Percentage of children \nFYE 2024\n(%)\n[note 3]",
    "Percentage of children \nFYE 2025\n(%)\n[note 3]",
]
# Invented figures for the United Kingdom, a region and a council in each
# nation, laid out as DWP lays them out. Sheffield has its code of April 2023,
# and Cardiff its names in English and Welsh.
BEFORE = [
    ["United Kingdom [note 4]", "K02000001", 2359000.0, 2429000.0, 0.188, 0.193],
    ["North East", "E12000001", 120000.0, 125000.0, 0.25, 0.26],
    ["Hartlepool", "E06000001", 4990.0, 5040.0, 0.275, 0.272],
    ["Sheffield", "E08000019", 28280.0, 29420.0, 0.275, 0.285],
    ["Cardiff / Caerdydd", "W06000015", 15000.0, 15500.0, 0.21, 0.22],
    ["Glasgow City", "S12000049", 21000.0, 22000.0, 0.23, 0.24],
    ["Belfast", "N09000003", 9000.0, 9200.0, 0.18, 0.19],
]
AFTER = [
    ["United Kingdom [note 4]", "K02000001", 3297000.0, 3269000.0, 0.263, 0.26],
    ["Hartlepool", "E06000001", 6130.0, 5920.0, 0.338, 0.319],
    ["Sheffield", "E08000019", 31700.0, 32580.0, 0.308, 0.316],
    ["Cardiff / Caerdydd", "W06000015", 19000.0, 19400.0, 0.27, 0.28],
    ["Glasgow City", "S12000049", 26000.0, "[x]", 0.29, "[x]"],
    ["Belfast", "N09000003", 11000.0, 11100.0, 0.22, 0.23],
]


def _workbook(
    header: list[Any] = HEADER, after: list[list[Any]] = AFTER, ahc: bool = True
) -> bytes:
    """A release's file with its two tables, each under a title of a few lines."""
    sheets = {
        "Contents": [["Contents"]],
        "7_BHC_Relative_LA": [*TITLE, header, *BEFORE],
    }
    if ahc:
        sheets["2_AHC_Relative_LA"] = [*TITLE, HEADER, *after]
    return ods(sheets)


def _serve(
    monkeypatch: pytest.MonkeyPatch,
    workbook: bytes,
    groups: list[dict[str, Any]] = GROUPS,
    attachments: list[dict[str, str]] = ATTACHMENTS,
) -> mock.MagicMock:
    """Answer for the collection and the release through the content API."""
    pages = {
        COLLECTION: {
            "details": {"collection_groups": groups},
            "links": {"documents": DOCUMENTS},
        },
        LATEST_PAGE: {"details": {"attachments": attachments}},
    }
    return serve_gov_uk(monkeypatch, pages, {LATEST_FILE: workbook})


@pytest.fixture(autouse=True)
def fetched_afresh() -> Iterator[None]:
    """Forget the figures read by another test."""
    clear_cache()
    yield
    clear_cache()


def test_each_council_has_its_latest_year(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, _workbook())

    councils = nw.from_native(load_low_income(), eager_only=True)

    assert councils.columns == [
        "geography_code",
        "geography_name",
        "year",
        "children_before_housing_costs",
        "share_before_housing_costs",
        "children_after_housing_costs",
        "share_after_housing_costs",
    ]
    rows = {row[0]: row for row in councils.rows()}
    assert set(rows) == {
        "E06000001",
        "E08000019",
        "W06000015",
        "S12000049",
        "N09000003",
    }
    # DWP's fractions are given as percentages.
    assert rows["E08000019"] == (
        "E08000019",
        "Sheffield",
        "FYE 2025",
        29420.0,
        pytest.approx(28.5),
        32580.0,
        pytest.approx(31.6),
    )
    assert rows["S12000049"][3:5] == (22000.0, pytest.approx(24.0))
    # A Welsh council keeps its English name, as other sources give it.
    assert rows["W06000015"][1] == "Cardiff"
    glasgow = councils.filter(nw.col("geography_code") == "S12000049")
    assert glasgow["children_after_housing_costs"].is_null().to_list() == [True]
    assert glasgow["share_after_housing_costs"].is_null().to_list() == [True]


def test_the_latest_release_is_found_from_the_collection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    get = _serve(monkeypatch, _workbook())

    load_low_income()

    assert [call.args[0] for call in get.call_args_list] == [
        COLLECTION,
        LATEST_PAGE,
        LATEST_FILE,
    ]


@pytest.mark.parametrize(
    ("workbook", "groups", "attachments"),
    [
        pytest.param(_workbook(), GROUPS[1:], ATTACHMENTS, id="no latest release"),
        pytest.param(_workbook(), GROUPS, ATTACHMENTS[:1], id="no spreadsheet"),
        pytest.param(
            _workbook(["Council", *HEADER[1:]]),
            GROUPS,
            ATTACHMENTS,
            id="no header row",
        ),
        pytest.param(
            _workbook([*HEADER[:5], "Rate FYE 2025"]),
            GROUPS,
            ATTACHMENTS,
            id="renamed",
        ),
        pytest.param(_workbook(ahc=False), GROUPS, ATTACHMENTS, id="no AHC table"),
        pytest.param(
            _workbook(after=[[row[0], f"Area {row[1]}", *row[2:]] for row in AFTER]),
            GROUPS,
            ATTACHMENTS,
            id="codes moved",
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
        ValueError, match="DWP's children in low income families statistics"
    ):
        load_low_income()
