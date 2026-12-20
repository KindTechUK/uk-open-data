"""People seeking asylum on Home Office support, as a need the analyses compare by."""

import json
from typing import Any
from unittest.mock import MagicMock

import pytest
from need_fakes import (
    CARDIFF_CENTRE,
    CARDIFF_RESIDENTS,
    COUNCIL_COUNTS,
    RUNS,
    area,
    keep_places,
    serve_gov_uk,
)
from spreadsheets import ods

from uk_open_data.analyses import AnalysisResult, run_analysis
from uk_open_data.analyses.datasets import download_datasets
from uk_open_data.asylum import api

NEED = "people_seeking_asylum_supported"
SUPPORT_FILE = (
    "https://assets.publishing.service.gov.uk/media/a/support-la-sep-2026.xlsx"
)
PAGES = {
    api.CONTENT_API_URL: {
        "details": {
            "attachments": [
                {
                    "title": (
                        "Asylum seekers in receipt of Home Office support by local "
                        "authority detailed datasets, year ending September 2026"
                    ),
                    "url": SUPPORT_FILE,
                }
            ]
        }
    }
}
HEADER = [
    "Date (as at...)",
    "Support Type",
    "UK Region / Nation",
    "Local Authority",
    "LAD Code",
    "Accommodation Type",
    "People",
]


def _row(council: str, code: str, support: str, housing: str, people: int) -> list:
    """One row of the dataset sheet, on the latest date."""
    return ["30 Sep 2026", support, "Region", council, code, housing, people]


# Invented counts. Lewisham's three rows add up to 500, under two spellings of
# its name, and Greenwich's two to 210. Mendip, now part of Somerset, is under
# its code before 2023. One of York's two counts is held back, so York has no
# total. Basildon and Manchester are not listed: no one there is on support.
ROWS = [
    ["30 Jun 2026", "Section 95", "London", "Lewisham", "E09000023", "Dispersal", 9],
    _row("Lewisham", "E09000023", "Section 95", "Dispersal Accommodation", 320),
    _row("Lewisham, London Borough of", "E09000023", "Section 95", "Subsistence", 80),
    _row("Lewisham", "E09000023", "Section 98", "Contingency - Hotel", 100),
    _row("Greenwich", "E09000011", "Section 95", "Dispersal Accommodation", 200),
    _row("Greenwich", "E09000011", "Section 4", "Dispersal Accommodation", 10),
    _row("Sheffield", "E08000039", "Section 95", "Dispersal Accommodation", 900),
    _row("Cardiff", "W06000015", "Section 95", "Dispersal Accommodation", 600),
    _row("Mendip", "E07000187", "Section 95", "Dispersal Accommodation", 40),
    _row("York", "E06000014", "Section 95", "Dispersal Accommodation", 30),
    _row("York", "E06000014", "Section 95", "Subsistence Only", "[x]"),
    _row("Glasgow City", "S12000049", "Section 95", "Dispersal Accommodation", 3000),
    _row("Belfast", "N09000003", "Section 95", "Dispersal Accommodation", 1000),
]


@pytest.fixture(autouse=True)
def gov_uk(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Serve the Home Office's workbook, and keep the residents and centres."""
    workbook = ods({"Data_Asy_D11": [["Asy_D11 dataset"], HEADER, *ROWS]})
    answer = serve_gov_uk(monkeypatch, PAGES, {SUPPORT_FILE: workbook})
    keep_places(CARDIFF_RESIDENTS, CARDIFF_CENTRE)
    return answer


def _asylum_support(result: AnalysisResult) -> Any:
    """The source the result cites for the asylum support figures."""
    return next(s for s in result.sources if s.id == "home-office-asylum-support")


def _compared(result: AnalysisResult) -> dict[str, int]:
    """The people counted in each local authority compared, by its code."""
    return {
        row["geography_code"]: row["people_in_need"]
        for row in result.table("by_local_authority").rows
    }


@pytest.mark.parametrize(("analysis_id", "rows", "options"), RUNS)
def test_each_need_analysis_takes_the_asylum_support_need(
    analysis_id: str, rows: list[dict], options: dict
) -> None:
    result = run_analysis(analysis_id, rows, options={"need": NEED, **options})

    assert _asylum_support(result).edition == "As at 30 Sep 2026"
    assert area(result) == "England and Wales"
    assert result.figure("people_in_need").unit == "people"


def test_each_council_counts_everyone_on_support_and_one_not_listed_none() -> None:
    result = run_analysis(
        "need-reach", COUNCIL_COUNTS, options={"need": NEED, "catchment_min_share": 1}
    )

    compared = _compared(result)
    assert {code: count for code, count in compared.items() if count} == {
        "E09000023": 500,
        "E09000011": 210,
        "E08000039": 900,
        "W06000015": 600,
        "E06000066": 40,
    }
    # Every council in England and Wales but York, one of whose counts is
    # held back, so it is never part-counted. None where none is listed.
    assert len(compared) == 317
    assert "E06000014" not in compared
    assert compared["E07000066"] == 0
    dumped = json.dumps(result.to_dict())
    assert "Glasgow" not in dumped
    assert "Belfast" not in dumped


def test_a_result_counts_people_seeking_asylum() -> None:
    result = run_analysis(
        "need-reach",
        COUNCIL_COUNTS,
        options={"need": NEED, "catchment": ["Lewisham", "Greenwich"]},
    )

    counted = result.figure("people_in_need")
    assert counted.label == (
        "People seeking asylum on Home Office support in the area you serve "
        "(People seeking asylum on Home Office support)"
    )
    assert counted.value == 710
    assert result.table("by_local_authority").headings["people_in_need"] == (
        "People seeking asylum on Home Office support"
    )
    assert any("hotels above all" in caveat for caveat in result.caveats)
    # The Home Office's notes say the table leaves out children seeking
    # asylum on their own, whom councils support.
    assert any(
        "children seeking asylum on their own" in caveat for caveat in result.caveats
    )
    # The result's own words say "people seeking asylum". Only the source it
    # cites keeps the Home Office's title for the table.
    payload = result.to_dict()
    said = json.dumps([payload["answer"], payload["caveats"], payload["figures"]])
    assert "asylum seekers" not in said.lower()


def test_keeping_the_need_fetches_the_workbook_once(gov_uk: MagicMock) -> None:
    kept = download_datasets("home-office-asylum-support")

    assert [path.name for path in kept["home-office-asylum-support"]] == [
        f"{NEED}.json"
    ]
    assert [call.args[0] for call in gov_uk.call_args_list] == [
        api.CONTENT_API_URL,
        SUPPORT_FILE,
    ]


def test_keeping_the_need_fetches_afresh_after_a_run(gov_uk: MagicMock) -> None:
    run_analysis("need-reach", COUNCIL_COUNTS, options={"need": NEED})
    asked = gov_uk.call_count

    download_datasets("home-office-asylum-support")

    assert gov_uk.call_count == asked + 2
