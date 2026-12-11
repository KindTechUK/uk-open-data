"""DWP's children in low income families as the need the analyses compare by."""

import json
from typing import Any
from unittest.mock import MagicMock

import pytest
from need_fakes import COUNCIL_COUNTS, RUNS, area, keep_places, serve_gov_uk
from spreadsheets import ods

from uk_open_data.analyses import AnalysisResult, run_analysis
from uk_open_data.analyses.datasets import download_datasets
from uk_open_data.low_income import api

RELEASE_PATH = "/government/statistics/children-in-low-income-families-2022-to-2025"
RELEASE = f"https://www.gov.uk/api/content{RELEASE_PATH}"
RELEASE_FILE = "https://assets.publishing.service.gov.uk/media/r/cilif-2022-2025.ods"
PAGES = {
    api.CONTENT_API_URL: {
        "details": {
            "collection_groups": [{"title": "Latest release", "documents": ["r"]}]
        },
        "links": {"documents": [{"content_id": "r", "base_path": RELEASE_PATH}]},
    },
    RELEASE: {"details": {"attachments": [{"url": RELEASE_FILE}]}},
}
HEADER = [
    "Local Authority [note 2]",
    "Area Code",
    "Number of children \nFYE 2025",
    "Percentage of children \nFYE 2025\n(%)\n[note 3]",
]
# Invented counts for councils in each nation. Sheffield has its code of April
# 2023, as DWP gives it.
BEFORE = [
    HEADER,
    ["United Kingdom [note 4]", "K02000001", 2429000.0, 0.193],
    ["Lewisham", "E09000023", 14000.0, 0.24],
    ["Greenwich", "E09000011", 13000.0, 0.22],
    ["Manchester", "E08000003", 40000.0, 0.36],
    ["Sheffield", "E08000019", 29420.0, 0.285],
    ["Cardiff", "W06000015", 15500.0, 0.22],
    ["Glasgow City", "S12000049", 22000.0, 0.24],
    ["Belfast", "N09000003", 9200.0, 0.19],
]
AFTER = [
    HEADER,
    ["United Kingdom [note 4]", "K02000001", 3269000.0, 0.26],
    ["Lewisham", "E09000023", 21000.0, 0.36],
    ["Greenwich", "E09000011", 19000.0, 0.32],
    ["Manchester", "E08000003", 45000.0, 0.41],
    ["Sheffield", "E08000019", 32580.0, 0.316],
    ["Cardiff", "W06000015", 19400.0, 0.28],
    ["Glasgow City", "S12000049", 26000.0, 0.29],
    ["Belfast", "N09000003", 11100.0, 0.23],
]
# The shared places are in England. These figures cover Wales too, so Cardiff
# joins them.
CARDIFF_RESIDENTS = (("W06000015", "Cardiff", 360000),)
CARDIFF_CENTRE = (("W06000015", 51.50, -3.20),)
NEEDS = [
    "children_in_low_income_families",
    "children_in_low_income_families_after_housing_costs",
]


@pytest.fixture(autouse=True)
def gov_uk(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Serve DWP's statistics, and keep the residents and centres the runs need."""
    workbook = ods(
        {
            "7_BHC_Relative_LA": [["Table 7"], *BEFORE],
            "2_AHC_Relative_LA": [["Table 2"], *AFTER],
        }
    )
    answer = serve_gov_uk(monkeypatch, PAGES, {RELEASE_FILE: workbook})
    keep_places(CARDIFF_RESIDENTS, CARDIFF_CENTRE)
    return answer


def _low_income(result: AnalysisResult) -> Any:
    """The source the result cites for the low income figures."""
    return next(s for s in result.sources if s.id == "dwp-children-low-income")


def _compared(result: AnalysisResult, table: str) -> dict[str, int]:
    """The children counted in each local authority compared, by its code."""
    return {
        row["geography_code"]: row["people_in_need"] for row in result.table(table).rows
    }


@pytest.mark.parametrize("need", NEEDS)
@pytest.mark.parametrize(("analysis_id", "rows", "options"), RUNS)
def test_each_need_analysis_takes_the_low_income_measures(
    analysis_id: str, rows: list[dict], options: dict, need: str
) -> None:
    result = run_analysis(analysis_id, rows, options={"need": need, **options})

    assert _low_income(result).edition == "FYE 2025"
    assert area(result) == "England and Wales"
    assert result.figure("people_in_need").unit == "children"


def test_councils_outside_england_and_wales_are_left_out() -> None:
    result = run_analysis(
        "need-reach",
        COUNCIL_COUNTS,
        options={"need": NEEDS[0], "catchment_min_share": 1},
    )

    assert _compared(result, "by_local_authority") == {
        "E09000023": 14000,
        "E09000011": 13000,
        "E08000003": 40000,
        "E08000039": 29420,
        "W06000015": 15500,
    }
    dumped = json.dumps(result.to_dict())
    assert "Glasgow" not in dumped
    assert "Belfast" not in dumped


def test_a_council_on_its_2023_code_joins_todays_councils() -> None:
    result = run_analysis(
        "need-reach",
        [{"local_authority": "Sheffield", "count": 60}, *COUNCIL_COUNTS],
        options={
            "need": NEEDS[1],
            "catchment": ["E08000039", "Lewisham", "Greenwich"],
        },
    )

    assert _compared(result, "by_local_authority") == {
        "E08000039": 32580,
        "E09000023": 21000,
        "E09000011": 19000,
    }
    assert "ons-code-history" in [source.id for source in result.sources]


def test_a_result_counts_children_not_people() -> None:
    result = run_analysis(
        "need-reach",
        COUNCIL_COUNTS,
        options={"need": NEEDS[0], "catchment": ["Lewisham", "Greenwich"]},
    )

    counted = result.figure("people_in_need")
    assert counted.label == (
        "Children in low income families in the area you serve (Children under "
        "16 in low income families, before housing costs)"
    )
    assert counted.value == 27000
    assert result.table("by_local_authority").headings["people_in_need"] == (
        "Children in low income families"
    )
    assert any(
        "claimed Child Benefit and Universal Credit, tax credits or Housing "
        "Benefit" in caveat
        for caveat in result.caveats
    )
    assert "children in need" not in json.dumps(result.to_dict()).lower()


def test_keeping_both_needs_fetches_the_file_once(gov_uk: MagicMock) -> None:
    """Both needs come from one file, so keeping them fetches it once (#241)."""
    kept = download_datasets("dwp-children-low-income")

    assert [path.name for path in kept["dwp-children-low-income"]] == [
        "children_in_low_income_families.json",
        "children_in_low_income_families_after_housing_costs.json",
    ]
    assert [call.args[0] for call in gov_uk.call_args_list] == [
        "https://www.gov.uk/api/content/government/collections/"
        "children-in-low-income-families-local-area-statistics",
        RELEASE,
        RELEASE_FILE,
    ]
