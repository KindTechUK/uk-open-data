"""MHCLG's homelessness counts as the need the analyses compare places by."""

from typing import Any
from unittest import mock

import pytest
import requests
from spreadsheets import ods

from uk_open_data.analyses import AnalysisInputError, AnalysisResult, run_analysis
from uk_open_data.analyses.access_distance import keep_centres
from uk_open_data.analyses.need_reach import (
    clear_need_cache,
    download_need_figures,
    keep_need_figures,
)
from uk_open_data.homelessness import api

NOTE = "invented for a test."
QUARTER_FILE = "https://assets.publishing.service.gov.uk/media/q/Detailed_LA_202606.ods"
PAGE = {
    "details": {
        "attachments": [
            {
                "title": "Detailed local authority level tables: April to June 2026",
                "url": QUARTER_FILE,
            }
        ]
    }
}
HEADER = ["Organisation Identification Code", "Area Name"]
# Invented counts for four councils. Basildon sent no figures for the quarter,
# and MHCLG held back York's count of temporary accommodation.
A1 = [
    [*HEADER, "Assessed as owed a duty \n\nOwed a prevention or relief duty\n\nTotal"],
    ["E92000001", "ENGLAND", 80600.0],
    ["E07000066", "Basildon", "[x]"],
    ["E09000023", "Lewisham", 655.0],
    ["E09000011", "Greenwich", 540.0],
    ["E08000003", "Manchester", 1410.0],
    ["E06000014", "York", 234.0],
    ["E08000039", "Sheffield", 770.0],
]
TA1 = [
    [*HEADER, "Households in TA \n\nTotal\n\n[note 34]"],
    ["E07000066", "Basildon", "[x]"],
    ["E09000023", "Lewisham", 2900.0],
    ["E09000011", "Greenwich", 1800.0],
    ["E08000003", "Manchester", 3050.0],
    ["E06000014", "York", "[c]"],
    ["E08000039", "Sheffield", 595.0],
]
RESIDENTS = (
    ("E07000066", "Basildon", 190000),
    ("E09000023", "Lewisham", 300000),
    ("E09000011", "Greenwich", 290000),
    ("E08000003", "Manchester", 550000),
    ("E06000014", "York", 200000),
    # The census has Sheffield under its code before April 2025.
    ("E08000019", "Sheffield", 556000),
)
CENTRES = (
    ("E07000066", 51.58, 0.45),
    ("E09000023", 51.45, -0.02),
    ("E09000011", 51.47, 0.05),
    ("E08000003", 53.48, -2.24),
    ("E06000014", 53.96, -1.08),
    # The centres are of today's councils, as the boundary service has them.
    ("E08000039", 53.38, -1.47),
)
COUNCIL_COUNTS = [
    {"local_authority": "Lewisham", "count": 120},
    {"local_authority": "Greenwich", "count": 40},
]
VOLUMES = [
    {"local_authority": "Lewisham", "volume": 1200},
    {"local_authority": "Greenwich", "volume": 300},
]
SITES = [{"latitude": 51.4613, "longitude": -0.0117}]
RUNS = [
    ("need-reach", COUNCIL_COUNTS, {"catchment_min_share": 1}),
    ("provision-gap", VOLUMES, {}),
    ("access-distance", SITES, {}),
]
NEEDS = ["owed_a_homelessness_duty", "in_temporary_accommodation"]


def _get(url: str, **kwargs: Any) -> mock.MagicMock:
    """Answer as gov.uk would, for the page and for the quarter's file."""
    if url == api.CONTENT_API_URL:
        return mock.MagicMock(status_code=200, json=mock.MagicMock(return_value=PAGE))
    if url == QUARTER_FILE:
        workbook = ods({"A1": [["Table A1"], A1[0], *A1[1:]], "TA1": TA1})
        return mock.MagicMock(status_code=200, content=workbook)
    raise requests.ConnectionError(f"not asked in this test: {url}")


@pytest.fixture(autouse=True)
def gov_uk(monkeypatch: pytest.MonkeyPatch) -> mock.MagicMock:
    """Serve MHCLG's tables, and keep the residents and centres the runs need."""
    answer = mock.MagicMock(side_effect=_get)
    monkeypatch.setattr("uk_open_data._http.requests.get", answer)
    keep_need_figures("residents", RESIDENTS, NOTE)
    keep_centres(CENTRES, NOTE)
    return answer


def _homelessness(result: AnalysisResult) -> Any:
    """The source the result cites for the homelessness figures."""
    return next(s for s in result.sources if s.id == "mhclg-homelessness")


def _area(result: AnalysisResult) -> str:
    """The area the result compared, as it names it."""
    return next(choice.value for choice in result.choices if choice.id == "catchment")


@pytest.mark.parametrize("need", NEEDS)
@pytest.mark.parametrize(("analysis_id", "rows", "options"), RUNS)
def test_each_need_analysis_takes_the_homelessness_measures(
    analysis_id: str, rows: list[dict], options: dict, need: str
) -> None:
    result = run_analysis(analysis_id, rows, options={"need": need, **options})

    assert _homelessness(result).edition == "April to June 2026"
    assert _area(result) == "England"
    counted = next(f for f in result.figures if f.id == "people_in_need")
    assert counted.unit == "households"
    assert counted.label.startswith("Households")


def test_councils_with_no_figures_are_named_in_a_warning() -> None:
    result = run_analysis(
        "need-reach",
        COUNCIL_COUNTS,
        options={"need": "in_temporary_accommodation", "catchment_min_share": 1},
    )

    assert (
        "MHCLG has no figures for April to June 2026 from 2 local authorities: "
        "Basildon; York. They are left out of the comparison."
    ) in result.warnings


def test_a_council_with_no_figures_is_not_taken_for_a_misspelt_name() -> None:
    rows = [*COUNCIL_COUNTS, {"local_authority": "E07000066", "count": 9}]

    run = run_analysis(
        "need-reach",
        rows,
        options={"need": "in_temporary_accommodation", "catchment_min_share": 1},
    )
    with pytest.raises(AnalysisInputError) as caught:
        run_analysis(
            "need-reach",
            rows,
            options={"need": "in_temporary_accommodation", "catchment": "Basildon"},
        )

    assert not [w for w in run.warnings if "Office for National Statistics" in w]
    assert str(caught.value).startswith(
        "MHCLG has no figures for April to June 2026 from 2 local authorities: "
        "Basildon; York."
    )
    assert "Office for National Statistics" not in str(caught.value)


def test_a_council_whose_code_changed_in_2025_joins_the_census() -> None:
    result = run_analysis(
        "need-reach",
        [{"local_authority": "Sheffield", "count": 60}, *COUNCIL_COUNTS],
        options={
            "need": "owed_a_homelessness_duty",
            # MHCLG's own code for Sheffield, which it took in 2025.
            "catchment": ["E08000039", "Lewisham", "Greenwich"],
        },
    )

    codes = [row["geography_code"] for row in result.table("by_local_authority").rows]
    assert "E08000039" in codes
    shading = next(choice for choice in result.choices if choice.id == "map_need")
    assert shading.value == "Households in need for each 1,000 residents"


def test_kept_homelessness_figures_keep_the_quarter_and_the_missing_councils(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    download_need_figures("in_temporary_accommodation")
    clear_need_cache()
    down = mock.MagicMock(side_effect=requests.ConnectionError("no network"))
    monkeypatch.setattr("uk_open_data._http.requests.get", down)

    result = run_analysis(
        "need-reach",
        COUNCIL_COUNTS,
        options={"need": "in_temporary_accommodation", "catchment_min_share": 1},
    )

    down.assert_not_called()
    assert _homelessness(result).edition.startswith(
        "April to June 2026. A copy kept on this machine, fetched from MHCLG on "
    )
    assert any(
        warning.startswith("MHCLG has no figures for April to June 2026 from 2 ")
        for warning in result.warnings
    )
