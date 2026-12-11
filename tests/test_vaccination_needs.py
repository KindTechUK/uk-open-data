"""UKHSA's childhood vaccinations as the needs the analyses compare by.

UKHSA publishes figures for upper-tier councils. How they are shared out comes
from the residents of each council at the 2021 Census, as ONS published them,
which ship with the package.
"""

from typing import Any
from unittest.mock import MagicMock

import pytest
from need_fakes import COUNCIL_COUNTS, RUNS, area, keep_places, serve_gov_uk
from spreadsheets import ods

from uk_open_data.analyses import AnalysisInputError, AnalysisResult, run_analysis
from uk_open_data.analyses.datasets import download_datasets, list_datasets
from uk_open_data.vaccinations import api

RELEASE_PATH = "/government/statistics/cover-programme-april-2025-to-march-2026"
RELEASE = f"https://www.gov.uk/api/content{RELEASE_PATH}"
RELEASE_FILE = (
    "https://assets.publishing.service.gov.uk/media/c/"
    "cover-annual-data-tables-2025-to-2026.ods"
)
PAGES = {
    api.CONTENT_API_URL: {
        "details": {
            "collection_groups": [{"title": "COVER annual reports", "documents": ["r"]}]
        },
        "links": {"documents": [{"content_id": "r", "base_path": RELEASE_PATH}]},
    },
    RELEASE: {
        "title": "Cover of vaccination evaluated rapidly (COVER) programme: "
        "April 2025 to March 2026",
        "details": {"attachments": [{"url": RELEASE_FILE}]},
    },
}
FIRST = ["Code", "Upper tier local authority", "Region name", "ODS code", "Note"]
# Invented counts for England and four upper-tier councils: the children who
# reached the age, and those vaccinated. Sheffield has its code before April
# 2025, as UKHSA gives it. Leicestershire's figures include Rutland's.
PLACES = [
    ["E92000001", "[z]", "England"],
    ["E09000023", "Lewisham", "London"],
    ["E09000011", "Greenwich", "London"],
    ["E10000018", "Leicestershire", "East Midlands"],
    ["E08000019", "Sheffield", "Yorkshire and The Humber"],
]
AT_24_MONTHS = [
    [577000.0, 507000.0],
    [4000.0, 3400.0],
    [3500.0, 3100.0],
    [7000.0, 6500.0],
    [5700.0, 5100.0],
]
AT_5_YEARS = [
    [628000.0, 579000.0, 526000.0],
    [4200.0, 4000.0, 3500.0],
    [3600.0, 3400.0, 3000.0],
    [7600.0, 7300.0, 6900.0],
    [6000.0, 5700.0, 5200.0],
]
LEICESTERSHIRE_DISTRICTS = [
    "E07000129",  # Blaby
    "E07000130",  # Charnwood
    "E07000131",  # Harborough
    "E07000132",  # Hinckley and Bosworth
    "E07000133",  # Melton
    "E07000134",  # North West Leicestershire
    "E07000135",  # Oadby and Wigston
]
RUTLAND = "E06000017"
# The councils beyond the shared places, with invented residents and centres,
# so a run reads them without fetching.
MORE_COUNCILS = [*LEICESTERSHIRE_DISTRICTS, RUTLAND]
NEEDS = ["children_without_mmr1_by_2", "children_without_mmr2_by_5"]


def _table(age: str, vaccines: list[str], figures: list[list[float]]) -> list[Any]:
    """One of UKHSA's tables of numbers, below its title."""
    header = [
        *FIRST,
        f"Number of children aged {age}",
        *(
            f"Number of children aged {age} vaccinated {vaccine}"
            for vaccine in vaccines
        ),
    ]
    rows = [
        [*place, "[z]", "[z]", *counts]
        for place, counts in zip(PLACES, figures, strict=True)
    ]
    return [[f"Children aged {age}"], header, *rows]


def _serve(monkeypatch: pytest.MonkeyPatch, at_24_months: str = "MMR1") -> MagicMock:
    """Serve UKHSA's statistics, naming the vaccine at 24 months as given.

    Returns:
        The stand-in for the web request, to see what was asked.
    """
    workbook = ods(
        {
            "T4b_UTLA12m": _table("12 months", ["MenB"], AT_24_MONTHS),
            "T5b_UTLA24m": _table("24 months", [at_24_months], AT_24_MONTHS),
            "T6b_UTLA5y": _table("5 years", ["MMR1", "MMR2"], AT_5_YEARS),
        }
    )
    return serve_gov_uk(monkeypatch, PAGES, {RELEASE_FILE: workbook})


@pytest.fixture(autouse=True)
def gov_uk(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Serve UKHSA's statistics, and keep the residents and centres runs need."""
    answer = _serve(monkeypatch)
    keep_places(
        tuple((code, code, 100000) for code in MORE_COUNCILS),
        tuple((code, 52.6 + i / 100, -1.1) for i, code in enumerate(MORE_COUNCILS)),
    )
    return answer


def _compared(result: AnalysisResult) -> dict[str, int]:
    """The children counted in each local authority compared, by its code."""
    table = result.table("by_local_authority")
    return {row["geography_code"]: row["people_in_need"] for row in table.rows}


@pytest.mark.parametrize("need", NEEDS)
@pytest.mark.parametrize(("analysis_id", "rows", "options"), RUNS)
def test_each_need_analysis_takes_the_vaccination_measures(
    analysis_id: str, rows: list[dict], options: dict, need: str
) -> None:
    result = run_analysis(analysis_id, rows, options={"need": need, **options})

    vaccinations = next(
        source
        for source in result.sources
        if source.id == "ukhsa-childhood-vaccinations"
    )
    assert vaccinations.edition == "April 2025 to March 2026"
    assert area(result) == "England"
    assert result.figure("people_in_need").unit == "children"


def test_councils_take_their_share_of_upper_tier_figures() -> None:
    result = run_analysis(
        "need-reach",
        [{"local_authority": "Sheffield", "count": 60}, *COUNCIL_COUNTS],
        options={
            "need": NEEDS[0],
            "catchment": ["Lewisham", "E08000039", *MORE_COUNCILS],
        },
    )

    # Leicestershire's 500 is shared with Rutland, by their residents: Blaby
    # 102,926, Charnwood 183,971, Harborough 97,625, Hinckley and Bosworth
    # 113,642, Melton 51,752, North West Leicestershire 104,706, Oadby and
    # Wigston 57,747 and Rutland 41,049, of 753,418. Lewisham and Sheffield are
    # their own upper tier, so take their figures as published, and Sheffield's
    # moves to its code of April 2025.
    assert _compared(result) == {
        "E09000023": 600,
        "E08000039": 600,
        "E07000129": 68,
        "E07000130": 122,
        "E07000131": 65,
        "E07000132": 75,
        "E07000133": 34,
        "E07000134": 69,
        "E07000135": 38,
        RUTLAND: 27,
    }


def test_a_result_counts_children_without_both_mmr_doses() -> None:
    result = run_analysis(
        "need-reach",
        COUNCIL_COUNTS,
        options={"need": NEEDS[1], "catchment": ["Lewisham", "Greenwich"]},
    )

    counted = result.figure("people_in_need")
    assert counted.label == (
        "Children without both MMR doses in the area you serve (Children without a "
        "second dose of MMR vaccine by age 5)"
    )
    # Lewisham's 4,200 less 3,500, and Greenwich's 3,600 less 3,000.
    assert counted.value == 1300
    assert result.table("by_local_authority").headings["people_in_need"] == (
        "Children without both MMR doses"
    )
    assert any(
        "UKHSA counts the City of London in Hackney's figures, the Isles of "
        "Scilly in Cornwall's and Rutland in Leicestershire's" in caveat
        for caveat in result.caveats
    )
    cited = [source.id for source in result.sources]
    assert "ukhsa-childhood-vaccinations" in cited
    assert "ons-local-authority-lookups" in cited


def test_keeping_both_needs_fetches_ukhsa_once(gov_uk: MagicMock) -> None:
    """Both needs come from one file, so keeping them fetches it once (#238)."""
    kept = download_datasets("ukhsa-childhood-vaccinations")

    assert [path.name for path in kept["ukhsa-childhood-vaccinations"]] == [
        "children_without_mmr1_by_2.json",
        "children_without_mmr2_by_5.json",
    ]
    assert [call.args[0] for call in gov_uk.call_args_list] == [
        api.CONTENT_API_URL,
        RELEASE,
        RELEASE_FILE,
    ]


def test_a_download_run_on_its_own_fetches_afresh(gov_uk: MagicMock) -> None:
    """Outside a run that keeps several, each download asks UKHSA again."""
    dataset = next(
        dataset
        for dataset in list_datasets()
        if dataset.source.id == "ukhsa-childhood-vaccinations"
    )

    for download in dataset.downloads:
        download()

    assert [call.args[0] for call in gov_uk.call_args_list].count(RELEASE_FILE) == 2


def test_a_renamed_vaccine_says_ukhsa_changed(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, at_24_months="MMR 1")

    with pytest.raises(AnalysisInputError) as caught:
        run_analysis("need-reach", COUNCIL_COUNTS, options={"need": NEEDS[0]})

    # The person chose a built-in need, not its table (#250).
    assert caught.value.option is None
    assert str(caught.value) == (
        "The need figures could not be loaded from UKHSA. UKHSA's statistics "
        "may have moved or changed. They are listed at https://www.gov.uk/"
        "government/collections/"
        "cover-of-vaccination-evaluated-rapidly-cover-programme-statistics."
    )
