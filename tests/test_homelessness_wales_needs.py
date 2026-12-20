"""The households Welsh councils helped, as needs the analyses compare by."""

from unittest.mock import MagicMock

import pytest
from need_fakes import area, keep_places, serve_gov_uk

from uk_open_data.analyses import AnalysisInputError, AnalysisResult, run_analysis
from uk_open_data.analyses.datasets import download_datasets
from uk_open_data.homelessness import wales

NEEDS = ["helped_under_prevention_duty_wales", "helped_under_relief_duty_wales"]
HEADER = "Data values,Data description,Period,Area,Outcomes,Notes"
OUTCOMES = (
    "Eligible, threatened with homelessness, prevention assistance provided "
    "(Section 66)",
    "Eligible, homeless, subject to duty to help to secure (Section 73)",
)
# Invented counts of households under the prevention and relief duties.
COUNTS = {
    "Cardiff": ("1377", "1791"),
    "Swansea": ("600", "810"),
    "Newport": ("450", ""),
}
TABLE = "\n".join(
    [
        HEADER,
        *(
            f'{count},Number,2025-26,{council},"{outcome}",'
            for council, counts in COUNTS.items()
            for count, outcome in zip(counts, OUTCOMES, strict=True)
        ),
        f'9999,Number,2024-25,Cardiff,"{OUTCOMES[0]}",',
    ]
)
# Places in Wales, with invented residents and centres.
WELSH_RESIDENTS = (
    ("W06000015", "Cardiff", 360000),
    ("W06000011", "Swansea", 240000),
    ("W06000022", "Newport", 160000),
)
WELSH_CENTRES = (
    ("W06000015", 51.50, -3.20),
    ("W06000011", 51.62, -3.94),
    ("W06000022", 51.58, -2.99),
)
COUNCIL_COUNTS = [
    {"local_authority": "Cardiff", "count": 120},
    {"local_authority": "Swansea", "count": 40},
]
RUNS = [
    ("need-reach", COUNCIL_COUNTS, {"catchment_min_share": 1}),
    (
        "provision-gap",
        [
            {"local_authority": "Cardiff", "volume": 1200},
            {"local_authority": "Swansea", "volume": 300},
        ],
        {},
    ),
    ("access-distance", [{"latitude": 51.48, "longitude": -3.18}], {}),
]


@pytest.fixture(autouse=True)
def statswales(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Serve the StatsWales table, and keep the residents and centres in Wales."""
    answer = serve_gov_uk(monkeypatch, {}, {wales.DATA_URL: TABLE.encode()})
    keep_places(WELSH_RESIDENTS, WELSH_CENTRES)
    return answer


def _compared(result: AnalysisResult) -> dict[str, int]:
    """The households counted in each local authority compared, by its code."""
    return {
        row["geography_code"]: row["people_in_need"]
        for row in result.table("by_local_authority").rows
    }


@pytest.mark.parametrize("need", NEEDS)
@pytest.mark.parametrize(("analysis_id", "rows", "options"), RUNS)
def test_each_need_analysis_takes_the_welsh_needs(
    analysis_id: str, rows: list[dict], options: dict, need: str
) -> None:
    result = run_analysis(analysis_id, rows, options={"need": need, **options})

    cited = next(s for s in result.sources if s.id == "welsh-government-homelessness")
    assert cited.edition == "2025-26"
    assert area(result) == "Wales"
    assert result.figure("people_in_need").unit == "households"


def test_each_council_counts_its_households_in_the_latest_year() -> None:
    result = run_analysis(
        "need-reach",
        COUNCIL_COUNTS,
        options={"need": NEEDS[0], "catchment_min_share": 1},
    )

    assert _compared(result) == {"W06000015": 1377, "W06000011": 600, "W06000022": 450}


def test_a_council_whose_count_is_held_back_is_left_out_and_named() -> None:
    result = run_analysis(
        "need-reach",
        COUNCIL_COUNTS,
        options={"need": NEEDS[1], "catchment_min_share": 1},
    )

    assert _compared(result) == {"W06000015": 1791, "W06000011": 810}
    assert any("Newport" in warning for warning in result.warnings)


def test_a_council_in_england_is_not_covered() -> None:
    with pytest.raises(AnalysisInputError) as raised:
        run_analysis(
            "need-reach",
            COUNCIL_COUNTS,
            options={"need": NEEDS[0], "catchment": ["Lewisham"]},
        )

    assert raised.value.option == "catchment"
    assert "council in England, which the need figures do not cover" in str(
        raised.value
    )


def test_a_result_says_wales_counts_its_duties_differently() -> None:
    result = run_analysis(
        "need-reach",
        COUNCIL_COUNTS,
        options={"need": NEEDS[1], "catchment": ["Cardiff", "Swansea"]},
    )

    counted = result.figure("people_in_need")
    assert counted.label == (
        "Households in need in the area you serve (Households in Wales helped "
        "under the homelessness relief duty)"
    )
    assert counted.value == 2601
    assert any(
        "Housing (Wales) Act 2014" in caveat and "count differently" in caveat
        for caveat in result.caveats
    )


def test_keeping_both_needs_fetches_statswales_once(statswales: MagicMock) -> None:
    """Both needs come from one table, so keeping them fetches it once (#241)."""
    kept = download_datasets("welsh-government-homelessness")

    assert [path.name for path in kept["welsh-government-homelessness"]] == [
        f"{need}.json" for need in NEEDS
    ]
    assert [call.args[0] for call in statswales.call_args_list] == [wales.DATA_URL]
