"""Need measures that come from outside Nomis and cover only some nations."""

import json
from dataclasses import replace

import pytest
from need_fakes import area

from uk_open_data.analyses import (
    AnalysisInputError,
    Source,
    _need,
    run_analysis,
)
from uk_open_data.analyses.access_distance import keep_centres
from uk_open_data.analyses.need_reach import keep_need_figures

NOTE = "invented for a test."
STAND_IN = "households"
# Invented figures from an invented publisher, for England only. Cardiff is in
# the figures, as a publisher's file might hold it, and must be left out.
FIGURES = (
    ("E09000023", "Lewisham", 900.0),
    ("E09000011", "Greenwich", 800.0),
    ("E08000003", "Manchester", 2000.0),
    ("W06000015", "Cardiff", 1000.0),
)
RESIDENTS = (
    ("E09000023", "Lewisham", 300000),
    ("E09000011", "Greenwich", 290000),
    ("E08000003", "Manchester", 550000),
    ("W06000015", "Cardiff", 360000),
)
CENTRES = (
    ("E09000023", 51.45, -0.02),
    ("E09000011", 51.47, 0.05),
    ("E08000003", 53.48, -2.24),
    ("W06000015", 51.50, -3.20),
)
SOURCE = Source(
    id="stand-in-households",
    name="Households owed a duty (invented)",
    publisher="An invented publisher",
    url="https://example.invalid/households",
    licence="Open Government Licence v3.0",
    edition="Invented for a test",
    used_for="People you are trying to reach: households owed a duty.",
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


@pytest.fixture(autouse=True)
def england_only_need(monkeypatch: pytest.MonkeyPatch) -> None:
    """Offer a need measure that comes from outside Nomis and covers England."""
    measure = _need.Measure(
        id=STAND_IN,
        label="Households owed a duty",
        source=SOURCE,
        fetch=lambda: _need.Figures(FIGURES),
        origin="an invented publisher",
        nations=("E",),
        reason="It counts the households the charity helps.",
        caveat="The figures are invented.",
    )
    monkeypatch.setitem(_need.MEASURES, STAND_IN, measure)
    keep_need_figures("residents", RESIDENTS, NOTE)
    keep_centres(CENTRES, NOTE)


def test_a_need_measure_can_come_from_outside_nomis() -> None:
    result = run_analysis(
        "need-reach",
        COUNCIL_COUNTS,
        options={"need": STAND_IN, "catchment_min_share": 1},
    )

    assert "stand-in-households" in [source.id for source in result.sources]
    assert area(result) == "England"
    assert "Cardiff" not in json.dumps(result.to_dict())


@pytest.mark.parametrize("catchment", ["Wales", "England and Wales"])
def test_naming_wales_with_an_england_only_measure_is_an_input_error(
    catchment: str,
) -> None:
    with pytest.raises(AnalysisInputError, match="The need figures do not cover Wales"):
        run_analysis(
            "need-reach",
            COUNCIL_COUNTS,
            options={"need": STAND_IN, "catchment": catchment},
        )


@pytest.mark.parametrize(
    ("catchment", "nation"),
    [
        ("Cardiff", "Wales"),
        ("Rhondda Cynon Taf County Borough Council", "Wales"),
        ("Aberdeen City Council", "Scotland"),
        # Swansea's official name, and a form of it councils also use (#252).
        ("City and County of Swansea", "Wales"),
        ("Swansea City and County Council", "Wales"),
        ("City and County Council of Swansea", "Wales"),
    ],
)
def test_naming_a_council_outside_an_england_only_measure_says_why(
    catchment: str, nation: str
) -> None:
    with pytest.raises(AnalysisInputError) as raised:
        run_analysis(
            "need-reach",
            COUNCIL_COUNTS,
            options={"need": STAND_IN, "catchment": [catchment]},
        )

    assert raised.value.option == "catchment"
    assert str(raised.value) == (
        f"The entry in 'Area you serve' is a council in {nation}, which the need "
        "figures do not cover. Leave it out, or name an area in England."
    )


@pytest.mark.parametrize(
    "catchment", ["Lewisham Council", "London Borough of Lewisham"]
)
def test_a_council_named_with_the_word_council_is_found(catchment: str) -> None:
    result = run_analysis(
        "need-reach",
        COUNCIL_COUNTS,
        options={"need": STAND_IN, "catchment": [catchment]},
    )

    assert area(result) == "Lewisham"


def test_a_council_the_figures_do_not_list_is_not_called_misspelt() -> None:
    with pytest.raises(AnalysisInputError) as raised:
        run_analysis(
            "need-reach",
            COUNCIL_COUNTS,
            options={"need": STAND_IN, "catchment": ["Birmingham"]},
        )

    assert raised.value.option == "catchment"
    assert str(raised.value) == (
        "The entry in 'Area you serve' is a council with no figure in the need "
        "figures. Leave it out."
    )


def test_london_is_not_the_city_of_london(monkeypatch: pytest.MonkeyPatch) -> None:
    city = ("E09000001", "City of London", 50.0)
    measure = replace(
        _need.MEASURES[STAND_IN], fetch=lambda: _need.Figures((*FIGURES, city))
    )
    monkeypatch.setitem(_need.MEASURES, STAND_IN, measure)
    keep_need_figures("residents", (*RESIDENTS, (*city[:2], 8600)), NOTE)

    result = run_analysis(
        "need-reach",
        COUNCIL_COUNTS,
        options={"need": STAND_IN, "catchment": ["London"]},
    )

    # The whole of London that the figures list, not the City of London alone.
    assert area(result) == "City of London, Greenwich, Lewisham"


def test_a_council_name_wins_over_a_wider_area() -> None:
    """North Yorkshire is the council, not the police force area with York."""
    with pytest.raises(AnalysisInputError) as raised:
        run_analysis(
            "need-reach",
            COUNCIL_COUNTS,
            options={"need": STAND_IN, "catchment": ["North Yorkshire"]},
        )

    assert str(raised.value) == (
        "The entry in 'Area you serve' is a council with no figure in the need "
        "figures. Leave it out."
    )


def test_a_wider_area_outside_the_figures_says_so() -> None:
    with pytest.raises(AnalysisInputError) as raised:
        run_analysis(
            "need-reach",
            COUNCIL_COUNTS,
            options={"need": STAND_IN, "catchment": ["North Wales"]},
        )

    assert raised.value.option == "catchment"
    assert str(raised.value) == (
        "The entry in 'Area you serve' is an area in Wales, which the need "
        "figures do not cover. Leave it out, or name an area in England."
    )


def test_naming_scotland_is_an_input_error() -> None:
    with pytest.raises(AnalysisInputError) as raised:
        run_analysis(
            "need-reach",
            COUNCIL_COUNTS,
            options={"need": STAND_IN, "catchment": "Scotland"},
        )

    assert raised.value.option == "catchment"
    assert str(raised.value) == (
        "The need figures do not cover Scotland. Name an area in England."
    )


@pytest.mark.parametrize(
    ("analysis_id", "rows", "options"),
    [
        ("need-reach", COUNCIL_COUNTS, {"catchment_min_share": 1}),
        ("provision-gap", VOLUMES, {}),
        ("access-distance", SITES, {}),
    ],
)
def test_the_whole_area_follows_the_measures_nations(
    analysis_id: str, rows: list[dict], options: dict
) -> None:
    result = run_analysis(analysis_id, rows, options={"need": STAND_IN, **options})

    assert area(result) == "England"
    assert "Cardiff" not in json.dumps(result.to_dict())
