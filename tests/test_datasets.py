"""The list of datasets the package loads, checked against what results cite."""

import unittest.mock as mock

import connector_fakes as fakes
import pandas as pd
import pytest

from uk_open_data.analyses import (
    list_analyses,
    list_datasets,
    reach_deprivation,
    run_analysis,
)
from uk_open_data.analyses.access_distance import keep_centres
from uk_open_data.analyses.need_reach import MEASURES, keep_need_figures
from uk_open_data.analyses.who_we_miss import keep_residents

NOTE = "invented for a test."
# data.gov.uk's six collections, as the keys in their addresses.
TOPICS = {
    "people",
    "business-and-economy",
    "environment",
    "government-and-parliament",
    "land-and-property",
    "transport",
}
NATIONS = {"E", "W", "S", "N"}

NEIGHBOURHOOD_COUNTS = [
    {"lsoa_code": "E01000001", "count": 12},
    {"lsoa_code": "E01000002", "count": 30},
]
POSTCODES = [{"postcode": fakes.SECRET_POSTCODE}] * 12
COUNCIL_COUNTS = [
    {"local_authority": "Lewisham", "count": 120},
    {"local_authority": "E09000011", "count": 40},
]
VOLUMES = [
    {"local_authority": "Lewisham", "volume": 1200},
    {"local_authority": "E09000011", "volume": 2.5},
]
GROUP_COUNTS = [
    {"group": "White British", "count": 220},
    {"group": "Black Caribbean", "count": 40},
    {"group": "Asian", "count": 30},
]
SEX_COUNTS = [{"group": "Female", "count": 200}, {"group": "Male", "count": 90}]
SEX_RESIDENTS = (
    ("E09000023", "Lewisham", {"Female": 155000, "Male": 145000}),
    ("E09000011", "Greenwich", {"Female": 152000, "Male": 148000}),
)
SITES = [{"latitude": 51.4613, "longitude": -0.0117}]
CENTRES = (("E09000011", 51.47, 0.05), ("E09000023", 51.45, -0.02))
LEWISHAM = {"catchment": ["Lewisham"]}

# Each analysis, in each way it can be run without the network: its id, the
# rows, and the options.
# Invented figures for one Welsh neighbourhood, in the index's own columns.
WALES = pd.DataFrame(
    {
        "geography_code": ["W01000240"],
        "geography_name": ["Rhyl West 2"],
        "lad_code": ["W06000004"],
        "lad_name": ["Denbighshire"],
        "imd_decile": [1],
        "population": [1745],
        "nation": ["W"],
    }
)
WELSH_COUNTS = [{"lsoa_code": "W01000240", "count": 20}]
RUNS = [
    ("reach-deprivation", NEIGHBOURHOOD_COUNTS, {}),
    ("reach-deprivation", WELSH_COUNTS, {}),
    ("reach-deprivation", POSTCODES, {"postcode_lookup": "online"}),
    ("reach-deprivation", POSTCODES, {"postcode_lookup": "offline"}),
    *[("need-reach", COUNCIL_COUNTS, {"need": need}) for need in MEASURES],
    *[("provision-gap", VOLUMES, {"need": need}) for need in MEASURES],
    ("who-we-miss", GROUP_COUNTS, LEWISHAM),
    ("who-we-miss", SEX_COUNTS, {**LEWISHAM, "characteristic": "sex"}),
    ("access-distance", SITES, {}),
]


@pytest.fixture
def with_wales(england, monkeypatch: pytest.MonkeyPatch) -> None:
    """Serve the small England, and one Welsh neighbourhood when Wales is asked."""

    def load_imd(nation: str, year: int) -> pd.DataFrame:
        return WALES.copy() if nation == "Wales" else fakes.england_frame()

    monkeypatch.setattr(reach_deprivation, "load_imd", load_imd)


@pytest.fixture
def kept_figures(postcode_table: None) -> None:
    """Keep invented public figures, so no analysis fetches anything."""
    for need in MEASURES:
        keep_need_figures(need, fakes.NEED, NOTE)
    keep_residents("ethnic_group", fakes.RESIDENTS, NOTE)
    keep_residents("sex", SEX_RESIDENTS, NOTE)
    keep_centres(CENTRES, NOTE)


@pytest.mark.usefixtures("with_wales", "kept_figures")
@pytest.mark.parametrize(("analysis_id", "rows", "options"), RUNS)
def test_every_source_a_result_cites_is_listed(
    analysis_id: str, rows: list[dict], options: dict
) -> None:
    def online(postcodes: list[str], *args: object, **kwargs: object) -> pd.DataFrame:
        """postcodes.io, placing every postcode in one Lewisham neighbourhood."""
        return pd.DataFrame({"geography_code": ["E01000001"] * len(postcodes)})

    with mock.patch(
        "uk_open_data.analyses._steps.postcodes_to_geography", side_effect=online
    ):
        result = run_analysis(analysis_id, rows, options=options)

    listed = {dataset.source.id: dataset for dataset in list_datasets()}
    for source in result.sources:
        assert source.id in listed, source.id
        assert analysis_id in listed[source.id].used_by, source.id


def test_each_dataset_names_known_topics_nations_and_analyses() -> None:
    analysis_ids = {info.id for info in list_analyses()}
    for dataset in list_datasets():
        assert dataset.topic in TOPICS, dataset.source.id
        assert dataset.nations, dataset.source.id
        assert set(dataset.nations) <= NATIONS, dataset.source.id
        assert set(dataset.used_by) <= analysis_ids, dataset.source.id
        assert dataset.area, dataset.source.id


def test_dataset_ids_are_unique() -> None:
    ids = [dataset.source.id for dataset in list_datasets()]
    assert len(ids) == len(set(ids))


def test_every_credit_line_is_filled_in() -> None:
    """A licence's credit lines are shown as they are, so none holds a blank."""
    for dataset in list_datasets():
        for line in dataset.source.attribution:
            assert "{" not in line, dataset.source.id
