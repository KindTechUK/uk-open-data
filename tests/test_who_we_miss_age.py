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
from uk_open_data.connector.analyses import run_analysis_on_counts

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
            for age in range(101):
                rows.append(
                    (code, name, _census_name(age), oldest if age == 100 else each)
                )
            # Totals of bands, after the single years, as one would overwrite
            # the count of age 4 if it were read.
            if query.get(AGE_COLUMN) != SINGLE_YEARS:
                rows.append((code, name, "Total: All usual residents", 99 * each))
                rows.append((code, name, "Aged 4 years and under", 5 * each))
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


# Every test runs with the census figures replaced.
pytestmark = pytest.mark.usefixtures("nomis")


def _people(result) -> list[tuple[str, int | None]]:
    """Each group's name and people, in the table's order."""
    return [(name, people) for name, people, _ in _by_group(result)]


def _by_group(result) -> list[tuple[str, int | None, int]]:
    """Each group's name, people and residents, in the table's order."""
    return [
        (row["group"], row["people"], row["residents"])
        for row in result.table("by_group").rows
    ]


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
        ("18-24 year olds", "Aged 18 to 24"),
        ("Ages 18-24", "Aged 18 to 24"),
        ("Age: 18-24", "Aged 18 to 24"),
        ("18\u201124", "Aged 18 to 24"),
        ("18\u221224", "Aged 18 to 24"),
        ("65 years and over", "Aged 65 and over"),
        ("Over 65s", "Aged 65 and over"),
        ("Under 18s", "Aged under 18"),
        ("16-200", "Aged 16 and over"),
        ("101+", "Aged 100 and over"),
        ("16 and under", "Aged under 17"),
        ("16 or younger", "Aged under 17"),
        ("Up to 16", "Aged under 17"),
        ("<=16", "Aged under 17"),
        ("Below 18", "Aged under 18"),
        ("Less than 18", "Aged under 18"),
        ("<18", "Aged under 18"),
        ("Under-18s", "Aged under 18"),
        ("U18", "Aged under 18"),
        (">= 65", "Aged 65 and over"),
        # ">" is strict, as "<" is: "> 64" is 65 and over.
        ("> 64", "Aged 65 and over"),
        ("65 & over", "Aged 65 and over"),
        ("25-34 yo", "Aged 25 to 34"),
        ("25-34 yrs.", "Aged 25 to 34"),
        ("25-34 y.o.", "Aged 25 to 34"),
        ("18-24 year-olds", "Aged 18 to 24"),
        ("Between 18 and 24", "Aged 18 to 24"),
        # Welsh, as bilingual forms write it.
        ("18-24 oed", "Aged 18 to 24"),
        ("Oed: 18-24", "Aged 18 to 24"),
        ("18 i 24", "Aged 18 to 24"),
        ("Rhwng 18 a 24", "Aged 18 to 24"),
        ("O dan 18 oed", "Aged under 18"),
        ("O dan 18", "Aged under 18"),
        ("Dan 18 oed", "Aged under 18"),
        ("Dros 65", "Aged 65 and over"),
        ("65 a hŷn", "Aged 65 and over"),
        ("65 oed a throsodd", "Aged 65 and over"),
        ("16 a iau", "Aged under 17"),
        ("Hyd at 16", "Aged under 17"),
        ("20 mlwydd oed", "Aged 16 to 24"),
    ],
)
def test_bands_are_read_however_a_form_writes_them(label: str, group: str):
    result = _run({label: 30})

    assert (group, 30) in _people(result)


def test_only_the_ages_the_bands_cover_are_compared():
    result = _run({"18-24": 50, "35-44": 50})

    assert _by_group(result) == [
        ("Aged 18 to 24", 50, 21000),
        ("Aged 35 to 44", 50, 30000),
    ]
    compared = next(s for s in result.working if s.title == "Compared these ages")
    assert "under 18, 25 to 34 and 45 and over" in compared.detail


def test_an_exact_age_goes_into_the_band_that_holds_it():
    result = _run({"Under 18": 20, "17": 10, "18-24": 20, "20": 15, "22": 15})

    assert _by_group(result) == [
        ("Aged under 18", 30, 54000),
        ("Aged 18 to 24", 50, 21000),
    ]


def test_an_exact_age_no_band_holds_goes_in_a_broad_band_cut_to_the_gap():
    result = _run({"18-24": 30, "35-44": 30, "30": 20})

    assert _people(result) == [
        ("Aged 18 to 24", 30),
        ("Aged 25 to 34", 20),
        ("Aged 35 to 44", 30),
    ]


def test_exact_ages_beside_one_band_fill_the_ages_it_leaves():
    result = _run({"90+": 15, "34": 20, "45": 30, "70": 40})

    assert _people(result) == [
        ("Aged under 16", 0),
        ("Aged 16 to 24", 0),
        ("Aged 25 to 34", 20),
        ("Aged 35 to 49", 30),
        ("Aged 50 to 64", 0),
        ("Aged 65 to 74", 40),
        ("Aged 75 to 89", 0),
        ("Aged 90 and over", 15),
    ]


def test_exact_ages_read_as_decimals_from_a_table_with_blanks_are_ages():
    ages = pd.DataFrame({"Age": [34, 19, 70] * 10 + [None]})

    result = run_analysis("who-we-miss", ages, columns={"group": "Age"}, options=BY_AGE)

    people = {name: n for name, n, _ in _by_group(result)}
    assert (people["Aged 16 to 24"], people["Aged 25 to 34"]) == (10, 10)
    assert people["Aged 65 to 74"] == 10


def test_the_residents_compared_are_called_those_of_the_ages_compared():
    result = _run({"18-24": 50, "35-44": 50})

    assert result.figure("residents").value == 51000
    assert "ages compared" in result.figure("residents").label
    assert not [c for c in result.caveats if "of every age" in c]
    compared = next(s for s in result.working if s.title.startswith("Set your"))
    assert "51,000 residents of the ages compared" in compared.detail


def test_exact_ages_with_no_bands_go_into_the_census_broad_bands():
    result = _run({str(age): 20 for age in (8, 19, 30, 40, 60, 70, 80)})

    assert _people(result) == [
        ("Aged under 16", 20),
        ("Aged 16 to 24", 20),
        ("Aged 25 to 34", 20),
        ("Aged 35 to 49", 20),
        ("Aged 50 to 64", 20),
        ("Aged 65 to 74", 20),
        ("Aged 75 and over", 20),
    ]


def test_labels_that_are_not_ages_are_left_out_unless_set_by_hand():
    people = {"Adult": 30, "Prefer not to say": 10, "Under 18": 40}

    left_out = _run(people)
    set_by_hand = _run(people, {"groups": {"Adult": "18+"}})

    assert left_out.figure("people_not_matched").value == 40
    assert any("left out of the shares" in w for w in left_out.warnings)
    assert _people(set_by_hand) == [
        ("Aged under 18", 40),
        ("Aged 18 and over", 30),
    ]


def test_an_age_where_one_band_ends_and_the_next_starts_goes_in_the_later():
    result = _run({"18-25": 20, "25-35": 30, "35-50": 30, "50+": 20, "25": 10})

    assert _by_group(result) == [
        ("Aged 18 to 24", 20, 21000),
        ("Aged 25 to 34", 40, 30000),
        ("Aged 35 to 49", 30, 45000),
        ("Aged 50 and over", 20, 150500),
    ]
    assert any("18 to 25 is compared as 18 to 24" in w for w in result.warnings)


def test_bands_written_with_less_and_greater_than_signs_meet_without_a_shift():
    result = _run({"<18": 20, "18-64": 40, ">64": 40})

    assert _people(result) == [
        ("Aged under 18", 20),
        ("Aged 18 to 64", 40),
        ("Aged 65 and over", 40),
    ]
    assert not any("compared as" in w for w in result.warnings)


@pytest.mark.parametrize(
    "label", ["Dan 18", "4a12", "12i30", "65aover", "16orunder", "Junior 16"]
)
def test_a_name_or_a_number_beside_an_age_is_not_a_band(label: str):
    # "Dan" is Welsh for "under", and a first name, so alone it is not read.
    group = describe_analysis("who-we-miss").roles[0]

    result = _run({label: 10, "Under 18": 30})

    assert result.figure("people_not_matched").value == 10
    assert not re.fullmatch(group.reported_pattern, label, re.IGNORECASE)
    assert not any("look like dates" in w for w in result.warnings)


def test_labels_that_look_like_dates_are_warned_about():
    # A spreadsheet shows the band "5-9" as "05-Sep", and "10-14" as "Oct-14".
    dates = {"05-Sep": 10, "Oct-14": 10, "2026-09-05 00:00:00": 10}

    with_dates = _run({"Under 5": 30, **dates})
    without = _run({"Under 5": 30, "Adult": 30})

    assert with_dates.figure("people_not_matched").value == 30
    assert any("look like dates" in w for w in with_dates.warnings)
    assert not any("look like dates" in w for w in without.warnings)


def test_bands_that_overlap_stop_the_run_and_are_named():
    with pytest.raises(AnalysisInputError) as raised:
        _run({"18-24": 20, "20-29": 20})

    assert raised.value.role == "group"
    assert "18 to 24" in str(raised.value)
    assert "20 to 29" in str(raised.value)


def test_the_connector_lets_band_labels_come_back_and_guards_the_rest():
    # "Under 18" comes back inside the group "Aged under 18", which the guard
    # allows only because the role's pattern matches it. A label with other
    # words in it would have the whole answer withheld if it came back, so the
    # warning about a label that is a date must not repeat it.
    labels = [
        "18-24",
        "Under 18",
        "65 and over",
        "Adult (carer)",
        "Prefer not",
        "05-Sep",
    ]

    answer = run_analysis_on_counts(
        "who-we-miss",
        [{"group": label, "count": 20} for label in labels],
        {"characteristic": "age", "catchment": "Lewisham"},
    )

    assert answer["status"] == "ok"
    groups = [row["group"] for row in answer["result"]["tables"][0]["rows"]]
    assert groups == ["Aged under 18", "Aged 18 to 24", "Aged 65 and over"]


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
