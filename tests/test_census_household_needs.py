"""Census 2021 counts of households as needs: deprivation and overcrowding.

Nomis is replaced with invented counts, so no test uses the network.
"""

from collections.abc import Iterator
from unittest import mock

import pandas as pd
import pytest
from need_fakes import COUNCIL_COUNTS, RESIDENTS, RUNS, keep_places

from uk_open_data.analyses import list_datasets, run_analysis

# Each need, with the Nomis table it reads, the table's column of categories,
# and the categories it adds up: deprived in three and in four dimensions, and
# one bedroom and two or more bedrooms fewer than needed.
NEEDS = {
    "households_deprived_in_three_or_more_dimensions": (
        "NM_2031_1",
        "c2021_dep_6",
        [4, 5],
    ),
    "overcrowded_households": ("NM_2070_1", "c2021_occrat_bedrooms_6", [4, 5]),
}
# Invented households in each of the two categories, as Nomis gives a row for
# each. Other places have 100 and 10.
HOUSEHOLDS = {"Lewisham": (5000, 400), "Greenwich": (3000, 200)}


@pytest.fixture(autouse=True)
def nomis() -> Iterator[list[tuple[str, dict]]]:
    """Answer for Nomis with invented counts, and record what it was asked."""
    asked: list[tuple[str, dict]] = []

    def load(dataset: str, **query: object) -> pd.DataFrame:
        asked.append((dataset, query))
        return pd.DataFrame(
            [
                {"geography_code": code, "geography_name": name, "obs_value": count}
                for code, name, _ in RESIDENTS
                for count in HOUSEHOLDS.get(name, (100, 10))
            ]
        )

    with mock.patch("uk_open_data.analyses._need.load_ons", side_effect=load):
        keep_places()
        yield asked


@pytest.mark.parametrize("need", NEEDS)
@pytest.mark.parametrize(("analysis_id", "rows", "options"), RUNS)
def test_each_need_analysis_asks_nomis_for_the_households_counted(
    nomis: list[tuple[str, dict]],
    need: str,
    analysis_id: str,
    rows: list[dict],
    options: dict,
) -> None:
    result = run_analysis(analysis_id, rows, options={"need": need, **options})

    dataset, column, categories = NEEDS[need]
    assert [(asked, query[column]) for asked, query in nomis] == [(dataset, categories)]
    counted = next(f for f in result.figures if f.id == "people_in_need")
    assert counted.unit == "households"
    assert counted.label.startswith("Households")


@pytest.mark.parametrize("need", NEEDS)
def test_a_council_counts_both_categories(need: str) -> None:
    result = run_analysis(
        "need-reach",
        COUNCIL_COUNTS,
        options={"need": need, "catchment": ["Lewisham", "Greenwich"]},
    )

    assert result.figure("people_in_need").value == 8600


@pytest.mark.parametrize(
    ("need", "counted"),
    [
        (
            "households_deprived_in_three_or_more_dimensions",
            "education, employment, health and disability, and housing",
        ),
        ("overcrowded_households", "fewer bedrooms than"),
    ],
)
def test_a_result_says_what_the_census_counted_and_when(
    need: str, counted: str
) -> None:
    result = run_analysis(
        "need-reach",
        COUNCIL_COUNTS,
        options={"need": need, "catchment": ["Lewisham", "Greenwich"]},
    )

    caveat = next(
        c for c in result.caveats if c.startswith("The figures count households")
    )
    assert "21 March 2021" in caveat
    assert counted in caveat


def test_both_tables_are_listed_for_each_need_analysis() -> None:
    listed = {dataset.source.id: dataset for dataset in list_datasets()}

    for table in ("nomis-nm_2031_1", "nomis-nm_2070_1"):
        assert set(listed[table].used_by) == {
            "need-reach",
            "provision-gap",
            "access-distance",
        }
