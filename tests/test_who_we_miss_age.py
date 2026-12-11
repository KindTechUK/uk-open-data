"""Who we are missing, by age: a charity's own age bands set against the census.

The census figures are replaced with invented residents by single year of age,
so no test uses the network.
"""

import re
import unittest.mock as mock

import pandas as pd
import pytest

from uk_open_data.analyses import (
    AnalysisInputError,
    describe_analysis,
    list_datasets,
    run_analysis,
)
from uk_open_data.analyses.who_we_miss import download_residents
from uk_open_data.connector.privacy import find_row_values

COLUMNS = {"group": "Age", "count": "Clients"}
BY_AGE = {"catchment": "Lewisham", "characteristic": "age"}
# The column of ages in Census 2021 table TS007, as Nomis names it.
AGE_COLUMN = "c2021_age_102"
# Codes 1 to 101 are the single years, from under 1 to 100 and over.
SINGLE_YEARS = "1...101"


def _census_name(age: int) -> str:
    """The name TS007 gives a single year of age."""
    if age == 0:
        return "Aged under 1 year"
    if age == 1:
        return "Aged 1 year"
    if age == 100:
        return "Aged 100 years and over"
    return f"Aged {age} years"


# Invented residents: in Lewisham 3,000 at each age from 0 to 99 and 500 aged
# 100 and over; in Greenwich 2,000 at each age and 100 aged 100 and over.
RESIDENTS = (
    ("E09000023", "Lewisham", 3000, 500),
    ("E09000011", "Greenwich", 2000, 100),
)


class _Nomis:
    """Stands in for Nomis's age table, and records what it was asked."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, dict]] = []

    def load(self, dataset: str, **query: object) -> pd.DataFrame:
        """Return residents by age, with the totals Nomis adds unless asked not to."""
        self.asked.append((dataset, query))
        rows = []
        for code, name, each, oldest in RESIDENTS:
            if query.get(AGE_COLUMN) != SINGLE_YEARS:
                rows.append((code, name, "Total: All usual residents", 99 * each))
                rows.append((code, name, "Aged 4 years and under", 5 * each))
            for age in range(101):
                rows.append(
                    (code, name, _census_name(age), oldest if age == 100 else each)
                )
        columns = ["geography_code", "geography_name", f"{AGE_COLUMN}_name"]
        return pd.DataFrame(rows, columns=[*columns, "obs_value"])


@pytest.fixture
def nomis():
    """Replace the census figures with the invented ones."""
    fake = _Nomis()
    with mock.patch(
        "uk_open_data.analyses.who_we_miss.load_ons", side_effect=fake.load
    ):
        yield fake


def _run(people: dict[str, int], options: dict | None = None):
    rows = [{"Age": label, "Clients": count} for label, count in people.items()]
    return run_analysis(
        "who-we-miss", rows, columns=COLUMNS, options={**BY_AGE, **(options or {})}
    )


def _by_group(result) -> list[tuple[str, int | None, int]]:
    """Each group's name, people and residents, in the table's order."""
    return [
        (row["group"], row["people"], row["residents"])
        for row in result.table("by_group").rows
    ]


@pytest.mark.usefixtures("nomis")
def test_people_are_grouped_by_their_own_bands_and_set_against_those_ages():
    result = _run(
        {
            "Under 18": 20,
            "18-24": 40,
            "25 to 34": 30,
            "Aged 35-44 years": 30,
            "45-64": 40,
            "65+": 40,
        }
    )

    assert _by_group(result) == [
        ("Aged under 18", 20, 54000),
        ("Aged 18 to 24", 40, 21000),
        ("Aged 25 to 34", 30, 30000),
        ("Aged 35 to 44", 30, 30000),
        ("Aged 45 to 64", 40, 60000),
        ("Aged 65 and over", 40, 105500),
    ]


@pytest.mark.usefixtures("nomis")
@pytest.mark.parametrize(
    ("label", "group"),
    [
        ("65 and over", "Aged 65 and over"),
        ("Over 65", "Aged 65 and over"),
        ("65 or older", "Aged 65 and over"),
        ("18–24", "Aged 18 to 24"),
        ("18 - 24 yrs", "Aged 18 to 24"),
        ("AGED 18 TO 24", "Aged 18 to 24"),
        ("Age 18-24 years old", "Aged 18 to 24"),
        ("16-200", "Aged 16 and over"),
    ],
)
def test_bands_are_read_however_a_form_writes_them(label: str, group: str):
    result = _run({label: 30, "Under 16": 30})

    assert (group, 30) in [(name, people) for name, people, _ in _by_group(result)]


@pytest.mark.usefixtures("nomis")
def test_only_the_ages_the_bands_cover_are_compared():
    result = _run({"18-24": 50, "35-44": 50})

    assert _by_group(result) == [
        ("Aged 18 to 24", 50, 21000),
        ("Aged 35 to 44", 50, 30000),
    ]
    compared = next(s for s in result.working if s.title == "Compared these ages")
    assert "under 18, 25 to 34 and 45 and over" in compared.detail


@pytest.mark.usefixtures("nomis")
def test_an_exact_age_goes_into_the_band_that_holds_it():
    result = _run({"Under 18": 20, "17": 10, "18-24": 20, "20": 15, "22": 15})

    assert _by_group(result) == [
        ("Aged under 18", 30, 54000),
        ("Aged 18 to 24", 50, 21000),
    ]


@pytest.mark.usefixtures("nomis")
def test_exact_ages_with_no_bands_go_into_the_census_broad_bands():
    result = _run({str(age): 20 for age in (8, 19, 30, 40, 60, 70, 80)})

    assert [(name, people) for name, people, _ in _by_group(result)] == [
        ("Aged under 16", 20),
        ("Aged 16 to 24", 20),
        ("Aged 25 to 34", 20),
        ("Aged 35 to 49", 20),
        ("Aged 50 to 64", 20),
        ("Aged 65 to 74", 20),
        ("Aged 75 and over", 20),
    ]


@pytest.mark.usefixtures("nomis")
def test_labels_that_are_not_ages_are_left_out_unless_set_by_hand():
    people = {"Adult": 30, "Prefer not to say": 10, "Under 18": 40}

    left_out = _run(people)
    set_by_hand = _run(people, {"groups": {"Adult": "18+"}})

    assert left_out.figure("people_not_matched").value == 40
    assert any("left out of the shares" in w for w in left_out.warnings)
    assert [(name, n) for name, n, _ in _by_group(set_by_hand)] == [
        ("Aged under 18", 40),
        ("Aged 18 and over", 30),
    ]


@pytest.mark.usefixtures("nomis")
def test_bands_that_overlap_stop_the_run_and_are_named():
    with pytest.raises(AnalysisInputError) as raised:
        _run({"18-24": 20, "20-29": 20})

    assert raised.value.role == "group"
    assert "18 to 24" in str(raised.value)
    assert "20 to 29" in str(raised.value)


@pytest.mark.usefixtures("nomis")
def test_a_label_with_other_words_never_comes_back():
    labels = {
        "18-24": 20,
        "Under 18": 20,
        "65 and over": 20,
        "Adult (carer)": 20,
        "Prefer not to say": 20,
    }
    pattern = describe_analysis("who-we-miss").roles[0].reported_pattern

    guarded = [label for label in labels if not re.fullmatch(pattern, label, re.I)]
    result = _run(labels)

    assert guarded == ["Adult (carer)", "Prefer not to say"]
    assert find_row_values(result.to_dict(), guarded) == []


def test_residents_by_age_are_kept_and_read_without_nomis(nomis):
    download_residents("age")
    nomis.asked.clear()

    result = _run({"Under 18": 20, "18+": 40})

    assert nomis.asked == []
    assert _by_group(result) == [
        ("Aged under 18", 20, 54000),
        ("Aged 18 and over", 40, 246500),
    ]


def test_the_census_age_table_is_listed_for_who_we_miss():
    listed = {dataset.source.id: dataset for dataset in list_datasets()}

    assert listed["nomis-nm_2027_1"].used_by == ("who-we-miss",)
