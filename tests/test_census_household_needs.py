"""Census 2021 needs: households deprived in three or more dimensions, and
people in overcrowded households.

Nomis is replaced with invented counts, so no test uses the network.
"""

from collections.abc import Iterator
from unittest import mock

import pandas as pd
import pytest
from need_fakes import COUNCIL_COUNTS, RESIDENTS, RUNS, keep_places

from uk_open_data.analyses import list_datasets, run_analysis

# Each need, with the Nomis table it reads, the categories it asks for, what it
# counts, and words its caveat says. Deprivation adds up households deprived in
# three and in four dimensions. Overcrowding counts everyone, of every ethnic
# group, in a household one bedroom or more short.
NEEDS = {
    "households_deprived_in_three_or_more_dimensions": (
        "NM_2031_1",
        {"c2021_dep_6": [4, 5]},
        "households",
        "education, employment, health and disability, and housing",
    ),
    "people_in_overcrowded_households": (
        "NM_2128_1",
        {"c2021_eth_8": 0, "c2021_occrat_bedrooms_5": 4},
        "people",
        "fewer bedrooms than",
    ),
}
# Invented counts for each table, a row for each category asked for. Other
# places have 100 in each.
COUNTS = {
    "NM_2031_1": {"Lewisham": (5000, 400), "Greenwich": (3000, 200)},
    "NM_2128_1": {"Lewisham": (24000,), "Greenwich": (15000,)},
}
# What each need counts in Lewisham and Greenwich together.
TOTALS = {
    "households_deprived_in_three_or_more_dimensions": 8600,
    "people_in_overcrowded_households": 39000,
}


def _counts(dataset: str, **_: object) -> pd.DataFrame:
    """Nomis's answer: a row for each category asked for in each council."""
    counts = COUNTS[dataset]
    others = (100,) * len(counts["Lewisham"])
    return pd.DataFrame(
        [
            {"geography_code": code, "geography_name": name, "obs_value": count}
            for code, name, _ in RESIDENTS
            for count in counts.get(name, others)
        ]
    )


@pytest.fixture(autouse=True)
def nomis() -> Iterator[mock.MagicMock]:
    """Answer for Nomis with invented counts, recording what it was asked."""
    with mock.patch(
        "uk_open_data.analyses._need.load_ons", side_effect=_counts
    ) as load:
        keep_places()
        yield load


@pytest.mark.parametrize("need", NEEDS)
@pytest.mark.parametrize(("analysis_id", "rows", "options"), RUNS)
def test_each_need_analysis_asks_nomis_for_what_is_counted(
    nomis: mock.MagicMock,
    need: str,
    analysis_id: str,
    rows: list[dict],
    options: dict,
) -> None:
    result = run_analysis(analysis_id, rows, options={"need": need, **options})

    dataset, categories, unit, _ = NEEDS[need]
    assert [
        (call.args[0], {column: call.kwargs[column] for column in categories})
        for call in nomis.call_args_list
    ] == [(dataset, categories)]
    counted = result.figure("people_in_need")
    assert counted.unit == unit
    assert counted.label.lower().startswith(unit)


@pytest.mark.parametrize("need", NEEDS)
def test_a_result_adds_up_the_categories_and_says_when_and_what_was_counted(
    need: str,
) -> None:
    result = run_analysis(
        "need-reach",
        COUNCIL_COUNTS,
        options={"need": need, "catchment": ["Lewisham", "Greenwich"]},
    )

    _, _, unit, words = NEEDS[need]
    assert result.figure("people_in_need").value == TOTALS[need]
    caveat = next(
        c for c in result.caveats if c.startswith(f"The figures count {unit}")
    )
    assert "21 March 2021" in caveat
    assert words in caveat


def test_both_tables_are_listed_for_each_need_analysis() -> None:
    listed = {dataset.source.id: dataset for dataset in list_datasets()}

    for table in ("nomis-nm_2031_1", "nomis-nm_2128_1"):
        assert set(listed[table].used_by) == {
            "need-reach",
            "provision-gap",
            "access-distance",
        }
