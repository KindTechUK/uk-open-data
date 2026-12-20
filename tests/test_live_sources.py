"""Ask every public source the package loads whether it still answers as expected.

The checks marked ``live`` reach the real services, so a normal run leaves them
out. Run them with ``uv run --group dev pytest -m live``; a scheduled workflow
runs them every week. Each check fetches through the package's own download or
load call, which raises when a source has moved or changed its columns, keeps
what it fetched in the test's own data folder, and reads it back, so a source
that answers with nothing fails too.
"""

import json
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path
from typing import Any

import narwhals as nw
import pytest

from uk_open_data import _http
from uk_open_data.analyses import clear_caches, list_datasets
from uk_open_data.analyses._ceremonial import CEREMONIAL_COUNTIES
from uk_open_data.analyses.access_distance import download_centres
from uk_open_data.analyses.need_reach import download_need_figures
from uk_open_data.analyses.sources import LIEUTENANCIES_ACT
from uk_open_data.analyses.who_we_miss import download_residents
from uk_open_data.areas import AREA_KINDS, local_authorities, local_authority_lookup
from uk_open_data.areas._ingestion import (
    code_history_answers,
    newest_council_codes,
    newest_lookups,
)
from uk_open_data.asylum import api as asylum_api
from uk_open_data.connectivity import download_connectivity, load_connectivity
from uk_open_data.crime import api as crime_api
from uk_open_data.education import list_publications, load_education
from uk_open_data.fuel_poverty import api as fuel_poverty_api
from uk_open_data.homelessness import api as homelessness_api
from uk_open_data.homelessness import wales as homelessness_wales
from uk_open_data.imd import api as imd_api
from uk_open_data.imd import download_imd, load_imd
from uk_open_data.low_income import api as low_income_api
from uk_open_data.ons import load_ons
from uk_open_data.postcodes import (
    download_postcode_table,
    lookup_postcodes,
    postcode_to_lsoa,
)
from uk_open_data.rural_urban import download_rural_urban, load_rural_urban
from uk_open_data.vaccinations import api as vaccinations_api

# A public building's postcode, so nothing about a person is sent.
PUBLIC_POSTCODE = "SW1A 1AA"
# DfE's "Absence for persistent and severe absentees", in "Pupil absence in
# schools in England".
PERSISTENT_ABSENCE = "019d209c-08dc-74b6-9edb-52d521406fcf"
# Columns that must have a value in every row, where a source gives them.
FILLED = (
    "geography_code",
    "lad_code",
    "lad_name",
    "imd_decile",
    "population",
    "lsoa_code",
    "latitude",
    "longitude",
)


def _index(nation: str, year: int) -> Any:
    """Download a nation's index and read the kept copy back."""
    download_imd(year, nation)
    return load_imd(nation=nation, year=year)


def _kept(path: Path, key: str) -> list[Any]:
    """The rows a download kept, read back from its file."""
    return json.loads(path.read_text(encoding="utf-8"))[key]


def _welsh_residents() -> Any:
    """Residents of every Welsh neighbourhood, as WIMD 2025 asks Nomis for them."""
    return load_ons(
        imd_api.SMALL_AREA_POPULATION,
        geography=imd_api.WALES_NEIGHBOURHOODS,
        time=imd_api.POPULATION_YEAR,
        gender=0,
        c_age=200,
        measures=20100,
        select=["geography_code", "obs_value"],
    )


def _connectivity() -> Any:
    """Download the connectivity scores and read the kept copy back."""
    download_connectivity()
    return load_connectivity()


def _rural_urban() -> Any:
    """Download the rural-urban classes and read the kept copy back."""
    download_rural_urban()
    return load_rural_urban()


def _homelessness() -> list[int | None]:
    """How many councils have each count, with None for a count none of them has."""
    councils = nw.from_native(homelessness_api.load_homelessness(), eager_only=True)
    return [councils[column].count() or None for column in homelessness_api.COUNTS]


def _homelessness_wales() -> list[Any]:
    """How many councils have each count in the latest year, and the year.

    Both needs' figures are kept too, so a column renamed is caught.
    """
    latest = nw.from_native(
        homelessness_wales.load_homelessness_wales("latest"), eager_only=True
    )
    return [
        latest["year"][0],
        *(latest[column].count() or None for column in homelessness_wales.COLUMNS),
        *_kept(download_need_figures("helped_under_prevention_duty_wales"), "figures"),
        *_kept(download_need_figures("helped_under_relief_duty_wales"), "figures"),
    ]


def _fuel_poverty() -> list[int | None]:
    """How many councils have each figure, with None for a figure none of them has."""
    councils = nw.from_native(fuel_poverty_api.load_fuel_poverty(), eager_only=True)
    return [councils[column].count() or None for column in fuel_poverty_api.FIGURES]


def _education() -> Any:
    """List DfE's publications, then load two figures of a data set by council.

    Two, so asking for more than one indicator in a query is checked too.
    """
    if len(list_publications()) == 0:
        msg = "DfE's statistics API lists no publications."
        raise AssertionError(msg)
    indicators = ["enrolment_count", "enrolment_percent"]
    loaded = load_education(PERSISTENT_ABSENCE, indicators=indicators)
    if not set(indicators) <= set(loaded.columns):
        msg = f"DfE's statistics API did not give both {indicators}."
        raise AssertionError(msg)
    return loaded


def _low_income() -> list[int | None]:
    """How many councils have each figure, with None for one none of them has."""
    councils = nw.from_native(low_income_api.load_low_income(), eager_only=True)
    return [councils[column].count() or None for column in low_income_api.COLUMNS]


def _vaccinations() -> list[int | None]:
    """How many councils have a figure for each vaccine at each age.

    Both needs' figures are kept too, so a vaccine renamed is caught.
    """
    table = nw.from_native(vaccinations_api.load_vaccinations(), eager_only=True)
    counted = table.group_by("age", "vaccine").agg(nw.col("not_vaccinated").count())
    return [
        *(count or None for count in counted["not_vaccinated"].to_list()),
        *_kept(download_need_figures("children_without_mmr1_by_2"), "figures"),
        *_kept(download_need_figures("children_without_mmr2_by_5"), "figures"),
    ]


def _asylum_support() -> list[Any]:
    """How many councils have people on support on the latest date, and the date.

    The need's figures are kept too, so a council column renamed is caught.
    """
    latest = nw.from_native(asylum_api.load_asylum_support("latest"), eager_only=True)
    return [
        latest["geography_code"].n_unique() or None,
        latest["date"][0],
        *_kept(download_need_figures("people_seeking_asylum_supported"), "figures"),
    ]


def _crime() -> list[int | None]:
    """How many partnerships have each kind of offence, None for one none has.

    The loader refuses a table without the offences the needs read, so one
    fetch checks both. ONS limits how often it is asked, so it is fetched once.
    """
    table = nw.from_native(crime_api.load_crime(), eager_only=True)
    offences = table.columns[table.columns.index("year") + 1 :]
    return [table[column].count() or None for column in offences]


def _ceremonial_counties() -> list[str]:
    """The Act's table of counties, which the package's must still follow.

    The package keeps the table, so a change to the Act shows here: the
    counties in its table, or the date of its latest amendment.
    """
    answer = _http.get(f"{LIEUTENANCIES_ACT.url}/data.xml")
    root = ET.fromstring(answer.content)
    xhtml = "{http://www.w3.org/1999/xhtml}"
    named = [
        " ".join("".join(cell.itertext()).split())
        for row in root.iter(f"{xhtml}tr")
        if (cell := row.find(f"{xhtml}td")) is not None
    ]
    # The 25 the Act's table lists come first in the package's table.
    if named != list(CEREMONIAL_COUNTIES)[:25]:
        msg = f"The Act's table of counties has changed: {named}."
        raise AssertionError(msg)
    valid = root.findtext(".//{http://purl.org/dc/terms/}valid", "")
    if not valid:
        msg = "legislation.gov.uk no longer says when the Act was last amended."
        raise AssertionError(msg)
    amended = date.fromisoformat(valid)
    if LIEUTENANCIES_ACT.edition != f"As amended to {amended.day} {amended:%B %Y}":
        msg = f"The Act was amended on {valid}: check the ceremonial counties."
        raise AssertionError(msg)
    return named


def _council_codes() -> list[str]:
    """ONS's newest council codes, which the shipped table must hold."""
    if not code_history_answers():
        msg = (
            "The Code History Database is not where areas/_ingestion.py says. "
            "Find the newest edition and change CHD_ITEM and CHD_EDITION there."
        )
        raise AssertionError(msg)
    codes = newest_council_codes()
    if codes != set(local_authorities()):
        msg = (
            "ONS lists council codes the package does not hold. Point "
            "areas/_ingestion.py at the newest Code History Database, run "
            "`uv run python -m uk_open_data.areas._ingestion` and commit the table."
        )
        raise AssertionError(msg)
    return sorted(codes)


def _area_lookups() -> list[int]:
    """ONS's newest lookups, which the shipped table must match."""
    newest = newest_lookups()
    for kind in AREA_KINDS:
        shipped = {
            (part.lad_code, part.area_code, part.area_name)
            for part in local_authority_lookup(kind)
        }
        if newest[kind] != shipped:
            msg = (
                f"ONS's newest {kind} lookup differs from the package's. Run "
                "`uv run python -m uk_open_data.areas._ingestion` and commit the "
                "tables."
            )
            raise AssertionError(msg)
    return [len(newest[kind]) for kind in AREA_KINDS]


def _postcode_table() -> list[str | None]:
    """Download the postcode table and place a public postcode with it."""
    download_postcode_table()
    return [postcode_to_lsoa(PUBLIC_POSTCODE)]


# One check for each listed dataset, by its id. Each returns what it read back.
PROBES: dict[str, Callable[[], Any]] = {
    "iod-2025": lambda: _index("England", 2025),
    "iod-2019": lambda: _index("England", 2019),
    "wimd-2025": lambda: _index("Wales", 2025),
    "nomis-nm_2014_1": _welsh_residents,
    "nomis-nm_2124_1": lambda: _kept(download_need_figures("unemployed"), "figures"),
    "nomis-nm_2028_1": lambda: [
        *_kept(download_need_figures("residents"), "figures"),
        *_kept(download_residents("sex"), "residents"),
    ],
    "nomis-nm_2041_1": lambda: _kept(download_residents("ethnic_group"), "residents"),
    "nomis-nm_2056_1": lambda: _kept(download_residents("disability"), "residents"),
    "nomis-nm_2031_1": lambda: _kept(
        download_need_figures("households_deprived_in_three_or_more_dimensions"),
        "figures",
    ),
    "nomis-nm_2128_1": lambda: _kept(
        download_need_figures("people_in_overcrowded_households"), "figures"
    ),
    "postcodes-io": lambda: lookup_postcodes([PUBLIC_POSTCODE]),
    "ons-postcode-lookup": _postcode_table,
    "ons-local-authority-centres": lambda: _kept(download_centres(), "centres"),
    "ons-neighbourhood-centres-2021": lambda: _kept(
        download_centres("neighbourhood"), "centres"
    ),
    "mysociety-composite-uk-imd": load_imd,
    "wimd-2019": lambda: load_imd(nation="Wales", year=2019),
    "simd-2020": lambda: load_imd(nation="Scotland"),
    "nimdm-2017": lambda: load_imd(nation="Northern Ireland"),
    "dft-connectivity-2025": _connectivity,
    "ons-rural-urban-2021": _rural_urban,
    "mhclg-homelessness": _homelessness,
    "welsh-government-homelessness": _homelessness_wales,
    "ons-code-history": _council_codes,
    "ons-local-authority-lookups": _area_lookups,
    "lieutenancies-act-1997": _ceremonial_counties,
    "desnz-fuel-poverty": _fuel_poverty,
    "dfe-education-statistics": _education,
    "dwp-children-low-income": _low_income,
    "ukhsa-childhood-vaccinations": _vaccinations,
    "ons-police-recorded-crime": _crime,
    "home-office-asylum-support": _asylum_support,
}


@pytest.fixture(autouse=True)
def nothing_held_from_another_check() -> Iterator[None]:
    """Fetch every source afresh, so one check never answers for another."""
    clear_caches()
    yield
    clear_caches()


def test_every_listed_dataset_has_a_live_check() -> None:
    """A dataset cannot join the list without a check that its source answers."""
    assert set(PROBES) == {dataset.source.id for dataset in list_datasets()}


@pytest.mark.live
@pytest.mark.parametrize("dataset_id", sorted(PROBES))
def test_the_source_still_answers(dataset_id: str) -> None:
    answer = PROBES[dataset_id]()

    if isinstance(answer, list):
        assert answer, dataset_id
        assert all(row is not None for row in answer), dataset_id
        return
    frame = nw.from_native(answer, eager_only=True)
    assert len(frame) > 0, dataset_id
    for column in FILLED:
        if column in frame.columns:
            assert frame[column].null_count() == 0, (dataset_id, column)
