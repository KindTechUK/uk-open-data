"""The analyses compare places in today's council codes, whatever their figures use."""

from unittest import mock

import pandas as pd
import requests

from uk_open_data.analyses import AnalysisResult, run_analysis
from uk_open_data.analyses.need_reach import keep_need_figures

COLUMNS = {"local_authority": "Area", "count": "Clients"}
NEED_TABLE = "NM_2124_1"
NOTE = "invented for a test."
# Invented counts for the four districts of Buckinghamshire before they became
# one council (E06000060) on 1 April 2020, and for Leeds.
NEED_IN_2019_CODES = (
    ("E07000004", "Aylesbury Vale", 400.0),
    ("E07000005", "Chiltern", 300.0),
    ("E07000006", "South Bucks", 200.0),
    ("E07000007", "Wycombe", 600.0),
    ("E08000035", "Leeds", 1000.0),
)
# Invented residents in the census's codes, those of 2023.
RESIDENTS_IN_2023_CODES = (
    ("E06000060", "Buckinghamshire", 550000.0),
    ("E08000035", "Leeds", 810000.0),
    ("E06000063", "Cumberland", 270000.0),
    ("E08000019", "Sheffield", 556000.0),
)


def _nomis(need: tuple[tuple[str, str, float], ...]) -> mock.MagicMock:
    """Stand in for Nomis: the need table, and residents for anything else."""

    def load(dataset: str, **query: object) -> pd.DataFrame:
        rows = need if dataset == NEED_TABLE else RESIDENTS_IN_2023_CODES
        return pd.DataFrame(
            rows, columns=["geography_code", "geography_name", "obs_value"]
        )

    return mock.MagicMock(side_effect=load)


def _counts(result: AnalysisResult) -> dict[str, tuple[float, int]]:
    """Each local authority compared: its need and the people counted there."""
    rows = result.table("by_local_authority").rows
    return {
        row["geography_code"]: (row["people_in_need"], row["people"]) for row in rows
    }


def _run_with_2019_need() -> AnalysisResult:
    """Need-reach on need figures given by the councils of 2019."""
    rows = [
        {"Area": "Buckinghamshire", "Clients": 50},
        {"Area": "Leeds", "Clients": 30},
    ]
    with mock.patch("uk_open_data.analyses._need.load_ons", _nomis(NEED_IN_2019_CODES)):
        return run_analysis(
            "need-reach",
            rows,
            columns=COLUMNS,
            options={"need": "unemployed", "catchment": ["Buckinghamshire", "Leeds"]},
        )


def test_figures_in_older_codes_are_compared_in_todays() -> None:
    result = _run_with_2019_need()

    assert _counts(result) == {"E06000060": (1500.0, 50), "E08000035": (1000.0, 30)}
    # The residents, in 2023's codes, join the need: the map shades by rate.
    shading = next(choice for choice in result.choices if choice.id == "map_need")
    assert shading.value == "People in need for each 1,000 residents"


def test_moving_codes_is_shown_and_cited() -> None:
    result = _run_with_2019_need()

    assert "Moved the need figures to today's council codes" in [
        step.title for step in result.working
    ]
    assert [s.id for s in result.sources].count("ons-code-history") == 1


def test_an_old_council_name_or_code_counts_under_its_successor() -> None:
    # Allerdale (E07000026) and Carlisle (E07000028) became part of Cumberland.
    rows = [
        {"Area": "Allerdale", "Clients": 20},
        {"Area": "E07000028", "Clients": 10},
        {"Area": "Leeds", "Clients": 10},
    ]
    need = (("E06000063", "Cumberland", 900.0), ("E08000035", "Leeds", 1000.0))
    with mock.patch("uk_open_data.analyses._need.load_ons", _nomis(need)):
        result = run_analysis(
            "need-reach",
            rows,
            columns=COLUMNS,
            options={"need": "unemployed", "catchment": ["Cumberland", "Leeds"]},
        )

    assert _counts(result) == {"E06000063": (900.0, 30), "E08000035": (1000.0, 10)}


def test_a_kept_copy_in_older_codes_still_works() -> None:
    # Copies kept by an earlier version hold the census's codes, those of 2023.
    keep_need_figures(
        "unemployed",
        [("E08000019", "Sheffield", 9000.0), ("E08000035", "Leeds", 12000.0)],
        NOTE,
    )
    keep_need_figures("residents", RESIDENTS_IN_2023_CODES, NOTE)
    rows = [{"Area": "Sheffield", "Clients": 40}, {"Area": "Leeds", "Clients": 20}]
    offline = mock.MagicMock(side_effect=requests.ConnectionError("no network"))

    with mock.patch("uk_open_data.analyses._need.load_ons", offline):
        result = run_analysis(
            "need-reach",
            rows,
            columns=COLUMNS,
            options={"need": "unemployed", "catchment": ["Sheffield", "Leeds"]},
        )

    offline.assert_not_called()
    assert _counts(result) == {"E08000039": (9000.0, 40), "E08000035": (12000.0, 20)}
