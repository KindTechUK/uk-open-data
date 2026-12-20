"""The list of datasets the package loads, checked against what results cite."""

import hashlib
import unittest.mock as mock

import connector_fakes as fakes
import pandas as pd
import pytest

from uk_open_data.analyses import (
    clear_caches,
    download_datasets,
    list_analyses,
    list_datasets,
    run_analysis,
)
from uk_open_data.analyses.access_distance import keep_centres
from uk_open_data.analyses.need_reach import MEASURES, keep_need_figures
from uk_open_data.analyses.who_we_miss import keep_residents
from uk_open_data.areas import local_authority_lookup
from uk_open_data.postcodes import (
    build_postcode_table,
    install_postcode_table,
    postcode_table_info,
)
from uk_open_data.postcodes.offline import PUBLISHED_TABLE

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
DISABILITY_COUNTS = [
    {"group": "Disabled", "count": 30},
    {"group": "Not disabled", "count": 170},
]
DISABILITY_RESIDENTS = (
    ("E09000023", "Lewisham", {"Disabled": 45000, "Not disabled": 255000}),
    ("E09000011", "Greenwich", {"Disabled": 48000, "Not disabled": 252000}),
)
SITES = [{"latitude": 51.4613, "longitude": -0.0117}]
CENTRES = (("E09000011", 51.47, 0.05), ("E09000023", 51.45, -0.02))
LEWISHAM = {"catchment": ["Lewisham"]}

WELSH_COUNTS = [{"lsoa_code": "W01000240", "count": 20}]
WELSH_COUNCILS = [{"local_authority": "Cardiff", "count": 120}]
WELSH_VOLUMES = [{"local_authority": "Cardiff", "volume": 1200}]


def _rows(need: str, english: list[dict], welsh: list[dict]) -> list[dict]:
    """The rows to run a need with: Welsh ones for a need that covers only Wales."""
    return english if "E" in MEASURES[need].nations else welsh


# Each analysis, in each way it can be run without the network: its id, the
# rows, and the options. A need for Wales alone is given Welsh councils.
RUNS = [
    ("reach-deprivation", NEIGHBOURHOOD_COUNTS, {}),
    ("reach-deprivation", WELSH_COUNTS, {}),
    ("reach-deprivation", POSTCODES, {"postcode_lookup": "online"}),
    ("reach-deprivation", POSTCODES, {"postcode_lookup": "offline"}),
    ("reach-connectivity", NEIGHBOURHOOD_COUNTS, {}),
    ("reach-connectivity", WELSH_COUNTS, {}),
    ("reach-connectivity", POSTCODES, {"postcode_lookup": "online"}),
    ("reach-connectivity", POSTCODES, {"postcode_lookup": "offline"}),
    ("reach-rural-urban", NEIGHBOURHOOD_COUNTS, {}),
    ("reach-rural-urban", WELSH_COUNTS, {}),
    ("reach-rural-urban", POSTCODES, {"postcode_lookup": "online"}),
    ("reach-rural-urban", POSTCODES, {"postcode_lookup": "offline"}),
    *[
        ("need-reach", _rows(need, COUNCIL_COUNTS, WELSH_COUNCILS), {"need": need})
        for need in MEASURES
    ],
    *[
        ("provision-gap", _rows(need, VOLUMES, WELSH_VOLUMES), {"need": need})
        for need in MEASURES
    ],
    ("who-we-miss", GROUP_COUNTS, LEWISHAM),
    ("who-we-miss", SEX_COUNTS, {**LEWISHAM, "characteristic": "sex"}),
    ("who-we-miss", DISABILITY_COUNTS, {**LEWISHAM, "characteristic": "disability"}),
    ("access-distance", SITES, {}),
]


@pytest.fixture
def nomis():
    """Replace Nomis with invented figures, and record what it was asked."""
    with mock.patch(
        "uk_open_data.analyses._need.load_ons", side_effect=fakes.need_frame
    ) as load:
        yield load


def _for_areas(
    by_council: tuple[tuple[str, str, int], ...], area: str
) -> tuple[tuple[str, str, int], ...]:
    """The figures given by council, as a need of a bigger area keeps them.

    Each council's figure is added to the area it is in, so a need published
    for partnerships, say, has figures for the partnerships of these councils.
    A council the lookup does not hold by today's code, such as Sheffield's
    code before April 2025, is left out: moving old codes is covered by the
    needs given by council.
    """
    if area == "council":
        return by_council
    counts = {code: count for code, _, count in by_council}
    totals: dict[str, int] = {}
    names: dict[str, str] = {}
    for part in local_authority_lookup(area):
        if part.lad_code in counts:
            totals[part.area_code] = (
                totals.get(part.area_code, 0) + counts[part.lad_code]
            )
            names[part.area_code] = part.area_name
    return tuple((code, names[code], total) for code, total in totals.items())


def _tables_asked(nomis: mock.Mock) -> list[str]:
    """The Nomis tables asked for, in order."""
    return [call.args[0] for call in nomis.call_args_list]


@pytest.fixture
def kept_figures(postcode_table: None) -> None:
    """Keep invented public figures, so no analysis fetches anything."""
    # With Sheffield's code before April 2025, as census figures have it, so
    # moving it to today's code, and citing how, is covered too.
    by_council = (*fakes.NEED, ("E08000019", "Sheffield", 500))
    for need, measure in MEASURES.items():
        keep_need_figures(need, _for_areas(by_council, measure.area), NOTE)
    keep_residents("ethnic_group", fakes.RESIDENTS, NOTE)
    keep_residents("sex", SEX_RESIDENTS, NOTE)
    keep_residents("disability", DISABILITY_RESIDENTS, NOTE)
    keep_centres(CENTRES, NOTE)


@pytest.mark.usefixtures("england", "connectivity", "rural_urban", "kept_figures")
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


def test_a_dataset_is_kept_by_its_id(nomis, empty_data_dir) -> None:
    kept = download_datasets(["nomis-nm_2124_1"])

    assert list(kept) == ["nomis-nm_2124_1"]
    assert {path.name for path in kept["nomis-nm_2124_1"]} == {
        "unemployed.json",
        "unemployed_women.json",
        "unemployed_men.json",
    }
    asked = nomis.call_count
    result = run_analysis("need-reach", COUNCIL_COUNTS, options={"need": "unemployed"})
    assert nomis.call_count == asked
    assert "nothing was fetched" in result.working[0].detail


@pytest.mark.parametrize("dataset_id", ["postcodes-io", "no-such-dataset"])
def test_a_dataset_that_cannot_be_kept_is_refused(
    dataset_id: str, nomis, empty_data_dir
) -> None:
    with pytest.raises(ValueError, match=dataset_id):
        download_datasets(["nomis-nm_2124_1", dataset_id])
    nomis.assert_not_called()
    assert not empty_data_dir.exists()


def test_every_dataset_an_analysis_uses_can_be_kept() -> None:
    """A server keeps what the analyses use, so a new one cannot be left out."""
    not_kept = {
        dataset.source.id
        for dataset in list_datasets()
        if dataset.used_by and not dataset.downloads
    }
    # A live service, and tables that come with the package.
    assert not_kept == {
        "postcodes-io",
        "ons-code-history",
        "ons-local-authority-lookups",
        "lieutenancies-act-1997",
    }


def test_each_dataset_kept_in_several_files_is_known() -> None:
    """A dataset kept in several files must not fetch one source file twice (#241).

    This is a reminder, not the check. A new one fails here so that whoever
    adds it also adds a test like ``test_keeping_both_needs_fetches_ukhsa_once``,
    which counts the requests, before listing it.
    """
    several = {
        dataset.source.id for dataset in list_datasets() if len(dataset.downloads) > 1
    }
    assert several == {
        # One published file for every need, each checked by such a test.
        "ukhsa-childhood-vaccinations",
        "ons-police-recorded-crime",
        "mhclg-homelessness",
        "welsh-government-homelessness",
        "dwp-children-low-income",
        # A Nomis query of its own for each file kept.
        "nomis-nm_2124_1",
        "nomis-nm_2028_1",
    }


def test_keeping_a_need_fetches_its_figures_afresh(nomis, empty_data_dir) -> None:
    """Figures held from an earlier run are not kept: they may be out of date."""
    run_analysis("need-reach", COUNCIL_COUNTS, options={"need": "unemployed"})

    download_datasets("nomis-nm_2124_1")

    # Once for the run, then once for each of the three needs kept.
    assert _tables_asked(nomis).count("NM_2124_1") == 4


def test_clearing_caches_fetches_the_figures_again(nomis) -> None:
    options = {"need": "unemployed"}
    run_analysis("need-reach", COUNCIL_COUNTS, options=options)
    run_analysis("need-reach", COUNCIL_COUNTS, options=options)
    assert _tables_asked(nomis).count("NM_2124_1") == 1

    clear_caches()
    run_analysis("need-reach", COUNCIL_COUNTS, options=options)
    assert _tables_asked(nomis).count("NM_2124_1") == 2


def test_keeping_a_dataset_with_no_need_forgets_no_need_figures(
    nomis, tmp_path, empty_data_dir
) -> None:
    """Need figures held in memory outlast a run that keeps no need."""
    source = tmp_path / "lookup.csv"
    source.write_text(fakes.POSTCODE_LOOKUP_CSV, encoding="utf-8")
    table = tmp_path / "postcodes.ktpc.gz"
    build_postcode_table(source, table, PUBLISHED_TABLE["edition"])
    install_postcode_table(table)
    options = {"need": "unemployed"}
    run_analysis("need-reach", COUNCIL_COUNTS, options=options)

    download_datasets(["ons-postcode-lookup"])

    run_analysis("need-reach", COUNCIL_COUNTS, options=options)
    assert _tables_asked(nomis).count("NM_2124_1") == 1


def test_an_empty_list_of_datasets_is_refused(nomis, empty_data_dir) -> None:
    with pytest.raises(ValueError, match="No dataset was named"):
        download_datasets([])
    nomis.assert_not_called()


def test_keeping_again_replaces_an_older_postcode_table(tmp_path, empty_data_dir):
    """A table left by an earlier version is replaced by this version's edition."""
    source = tmp_path / "lookup.csv"
    source.write_text(fakes.POSTCODE_LOOKUP_CSV, encoding="utf-8")
    older, current = tmp_path / "older.ktpc.gz", tmp_path / "current.ktpc.gz"
    build_postcode_table(source, older, "May 2020")
    build_postcode_table(source, current, PUBLISHED_TABLE["edition"])
    install_postcode_table(older)
    content = current.read_bytes()
    published = {
        **PUBLISHED_TABLE,
        "url": "https://example.org/postcodes.ktpc.gz",
        "sha256": hashlib.sha256(content).hexdigest(),
    }
    answer = mock.MagicMock(content=content)

    with (
        mock.patch("uk_open_data.postcodes.offline.PUBLISHED_TABLE", published),
        mock.patch("requests.get", return_value=answer) as get,
    ):
        download_datasets(["ons-postcode-lookup"])
        assert postcode_table_info()["edition"] == PUBLISHED_TABLE["edition"]
        # This version's edition is installed now, so it is not fetched again.
        download_datasets(["ons-postcode-lookup"])
    assert get.call_count == 1
