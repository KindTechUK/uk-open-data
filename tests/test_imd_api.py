"""
Unit tests for the KindTech IMD API.

The composite dataset fetch is mocked so tests are isolated and repeatable.
"""

import unittest.mock as mock

import pandas as pd
import pytest
import requests

from uk_open_data.imd import api as imd_api
from uk_open_data.imd import download_imd, imd_path, keep_imd, kept_imd_note, load_imd

# Minimal composite CSV: the real columns, two rows per nation.
_CSV = (
    "nation,lsoa,overall_local_score,income_score,employment_score,"
    "UK_IMD_E_score,original_decile,E_expanded_decile,UK_IMD_E_rank,"
    "UK_IMD_E_pop_decile,UK_IMD_E_pop_quintile\n"
    "E,E01021988,92.7,56.9,53.4,92.7,1,1.0,1.0,1,1\n"
    "W,W01000240,86.6,61.0,43.0,90.3,1,1.0,2.0,1,1\n"
    "S,S01007101,70.0,40.0,30.0,71.2,2,2.0,5000.0,4,2\n"
    "N,N00000001,60.0,35.0,25.0,61.0,3,3.0,9000.0,7,4\n"
)


@pytest.fixture(autouse=True)
def _clear_cache():
    """The connector caches fetched data per URL — reset between tests."""
    imd_api._CACHE.clear()
    imd_api._ROWS.clear()
    yield
    imd_api._CACHE.clear()
    imd_api._ROWS.clear()


def _mock_get():
    resp = mock.MagicMock()
    resp.raise_for_status = mock.MagicMock()
    resp.text = _CSV
    return resp


@mock.patch("uk_open_data._http.requests.get")
def test_load_imd_uk_all_nations(mock_get):
    mock_get.return_value = _mock_get()

    df = load_imd()

    assert isinstance(df, pd.DataFrame)
    assert len(df) == 4
    assert set(df["nation"]) == {"E", "W", "S", "N"}
    # Columns are renamed to KindTech names.
    assert "geography_code" in df.columns
    assert "imd_decile" in df.columns
    assert "UK_IMD_E_rank" not in df.columns


@mock.patch("uk_open_data._http.requests.get")
def test_geography_code_and_rank_mapping(mock_get):
    mock_get.return_value = _mock_get()

    df = load_imd().sort_values("imd_rank").reset_index(drop=True)

    # UK-wide rank interleaves nations: England rank 1, Wales rank 2.
    assert df.loc[0, "geography_code"] == "E01021988"
    assert df.loc[1, "geography_code"] == "W01000240"
    assert df.loc[1, "nation"] == "W"


# Raw source rows (as the readers return them) for the three official indices.
# Two rows each, most-deprived first, so the derived decile is checkable.
_WALES_ROWS = [
    {
        "LSOA code": "W01000001",
        "LSOA name (Eng)": "Area 1",
        "WIMD 2019": 1,
        "Income": 5,
        "Employment": 6,
        "Health": 7,
        "Education": 8,
        "Access to Services": 9,
        "Housing": 10,
        "Community Safety": 11,
        "Physical Environment": 12,
    },
    {
        "LSOA code": "W01000002",
        "LSOA name (Eng)": "Area 2",
        "WIMD 2019": 2,
        "Income": 1,
        "Employment": 2,
        "Health": 3,
        "Education": 4,
        "Access to Services": 5,
        "Housing": 6,
        "Community Safety": 7,
        "Physical Environment": 8,
    },
]
_SCOTLAND_ROWS = [
    {
        "Data_Zone": "S01006506",
        "SIMD2020v2_Rank": 1,
        "SIMD2020v2_Income_Domain_Rank": 3,
        "SIMD2020_Employment_Domain_Rank": 4,
        "SIMD2020_Health_Domain_Rank": 5,
        "SIMD2020_Education_Domain_Rank": 6,
        "SIMD2020_Access_Domain_Rank": 7,
        "SIMD2020_Crime_Domain_Rank": 8,
        "SIMD2020_Housing_Domain_Rank": 9,
        "Total_population": 894,
    },
    {
        "Data_Zone": "S01006507",
        "SIMD2020v2_Rank": 2,
        "SIMD2020v2_Income_Domain_Rank": 30,
        "SIMD2020_Employment_Domain_Rank": 40,
        "SIMD2020_Health_Domain_Rank": 50,
        "SIMD2020_Education_Domain_Rank": 60,
        "SIMD2020_Access_Domain_Rank": 70,
        "SIMD2020_Crime_Domain_Rank": 80,
        "SIMD2020_Housing_Domain_Rank": 90,
        "Total_population": 600,
    },
]
_NI_ROWS = [
    {
        "SOA2001": "95AA01S1",
        "SOA2001name": "Aldergrove_1",
        "MDM_rank": 1,
        "D1_Income_rank": 2,
        "D2_Empl_rank": 3,
        "D3_Health_rank": 4,
        "P4_Education_rank": 5,
        "P5_Access_rank": 6,
        "D6_LivEnv_rank": 7,
        "D7_CD_rank": 8,
    },
    {
        "SOA2001": "95AA01S2",
        "SOA2001name": "Aldergrove_2",
        "MDM_rank": 2,
        "D1_Income_rank": 20,
        "D2_Empl_rank": 30,
        "D3_Health_rank": 40,
        "P4_Education_rank": 50,
        "P5_Access_rank": 60,
        "D6_LivEnv_rank": 70,
        "D7_CD_rank": 80,
    },
]


def test_decile_from_rank_boundaries():
    # Within-nation decile, 1 = most deprived 10%, over Scotland's 6976 zones.
    assert imd_api._decile_from_rank(1, 6976) == 1
    assert imd_api._decile_from_rank(698, 6976) == 1
    assert imd_api._decile_from_rank(699, 6976) == 2
    assert imd_api._decile_from_rank(6976, 6976) == 10


@mock.patch("uk_open_data.imd.api._national_source_rows")
def test_wales_official_domains(mock_rows):
    mock_rows.return_value = _WALES_ROWS

    by_name = load_imd(nation="Wales", year=2019)
    by_code = load_imd(nation="W", year=2019)

    assert list(by_name["geography_code"]) == list(by_code["geography_code"])
    assert by_name.loc[0, "geography_code"] == "W01000001"
    assert by_name.loc[0, "nation"] == "W"
    assert by_name.loc[0, "imd_rank"] == 1
    assert by_name.loc[0, "imd_decile"] == 1  # rank 1 (most deprived) -> decile 1
    # Wales-specific domains surface as <domain>_rank.
    for domain in ["community_safety", "physical_environment", "housing", "access"]:
        assert f"{domain}_rank" in by_name.columns
    # Within-nation only — no UK composite columns.
    assert "nation_decile" not in by_name.columns


@mock.patch("uk_open_data.imd.api._national_source_rows")
def test_scotland_official_domains_with_population(mock_rows):
    mock_rows.return_value = _SCOTLAND_ROWS

    scotland = load_imd(nation="Scotland")

    assert scotland.loc[0, "geography_code"] == "S01006506"  # Data Zone
    assert scotland.loc[0, "imd_rank"] == 1
    assert scotland.loc[0, "imd_decile"] == 1
    assert scotland.loc[0, "crime_rank"] == 8
    assert scotland.loc[0, "population"] == 894  # SIMD ships a denominator


@mock.patch("uk_open_data.imd.api._national_source_rows")
def test_ni_official_domains(mock_rows):
    mock_rows.return_value = _NI_ROWS

    ni = load_imd(nation="Northern Ireland")

    assert ni.loc[0, "geography_code"] == "95AA01S1"  # SOA
    assert ni.loc[0, "geography_name"] == "Aldergrove_1"
    assert ni.loc[0, "imd_decile"] == 1
    # NI-specific domains.
    assert ni.loc[0, "living_environment_rank"] == 7
    assert ni.loc[0, "crime_disorder_rank"] == 8


@mock.patch("uk_open_data._http.requests.get")
def test_northern_ireland_download_error_is_raised(mock_get):
    # Open Data NI answers an error page instead of the CSV.
    resp = mock.MagicMock()
    resp.raise_for_status.side_effect = requests.HTTPError("404 Not Found")
    resp.text = "<!DOCTYPE html><html><body>Not found</body></html>"
    mock_get.return_value = resp

    with pytest.raises(requests.HTTPError):
        load_imd(nation="Northern Ireland")


# The NIMDM 2017 file in miniature: the columns the loader reads.
_NI_CSV = (
    "SOA2001,SOA2001name,MDM_rank,D1_Income_rank,D2_Empl_rank,D3_Health_rank,"
    "P4_Education_rank,P5_Access_rank,D6_LivEnv_rank,D7_CD_rank\n"
    "95AA01S1,Aldergrove_1,1,2,3,4,5,6,7,8\n"
    "95AA01S2,Aldergrove_2,890,880,870,860,850,840,830,820\n"
)


def test_a_northern_ireland_page_that_is_not_the_index_is_not_kept() -> None:
    page = mock.MagicMock(status_code=200, text="<html><body>Moved</body></html>")
    index = mock.MagicMock(status_code=200, text=_NI_CSV)

    with (
        mock.patch("uk_open_data.imd.api.requests.get", return_value=page),
        pytest.raises(ValueError, match="no rows of the index"),
    ):
        load_imd(nation="Northern Ireland")
    with mock.patch("uk_open_data.imd.api.requests.get", return_value=index):
        ni = load_imd(nation="Northern Ireland")

    assert list(ni["geography_code"]) == ["95AA01S1", "95AA01S2"]


def test_unknown_nation_raises():
    with pytest.raises(ValueError, match="Unknown nation"):
        load_imd(nation="Narnia")


@mock.patch("uk_open_data._http.requests.get")
def test_composite_cached_across_calls(mock_get):
    mock_get.return_value = _mock_get()

    load_imd()  # UK composite
    load_imd(nation="UK")

    # Fetched once despite two calls — the parsed composite frame is cached.
    mock_get.assert_called_once()


# --- year=2025 (latest national index) -------------------------------------

_RANK = "Rank (where 1 is most deprived)"
_DEC = "Decile (where 1 is most deprived 10% of LSOAs)"

_ENGLAND_2025_CSV = (
    "LSOA code (2021),LSOA name (2021),"
    "Local Authority District code (2024),Local Authority District name (2024),"
    f"Index of Multiple Deprivation (IMD) Score,"
    f"Index of Multiple Deprivation (IMD) {_RANK},"
    f"Index of Multiple Deprivation (IMD) {_DEC},"
    f"Income Score (rate),Income {_RANK},Income {_DEC},"
    f"Employment Score (rate),Employment {_RANK},Employment {_DEC},"
    f'"Education, Skills and Training Score",'
    f'"Education, Skills and Training {_RANK}",'
    f'"Education, Skills and Training {_DEC}",'
    f"Health Deprivation and Disability Score,"
    f"Health Deprivation and Disability {_RANK},"
    f"Health Deprivation and Disability {_DEC},"
    f"Crime Score,Crime {_RANK},Crime {_DEC},"
    f"Barriers to Housing and Services Score,"
    f"Barriers to Housing and Services {_RANK},"
    f"Barriers to Housing and Services {_DEC},"
    f"Living Environment Score,Living Environment {_RANK},Living Environment {_DEC},"
    "Total population: mid 2022\n"
    "E01000001,City of London 001A,E09000001,City of London,"
    "8.7,26525,8,"  # overall IMD: score, rank, decile
    "0.013,9001,9,"  # income
    "0.02,9002,8,"  # employment
    "0.1,9003,7,"  # education
    "0.2,9004,6,"  # health
    "0.3,9005,5,"  # crime
    "0.4,9006,4,"  # housing
    "0.5,9007,3,"  # living environment
    "1523\n"  # population
)


@mock.patch("uk_open_data._http.requests.get")
def test_england_2025_on_2021_lsoas_with_domains(mock_get):
    resp = mock.MagicMock()
    resp.raise_for_status = mock.MagicMock()
    resp.text = _ENGLAND_2025_CSV
    mock_get.return_value = resp

    df = load_imd(nation="England", year=2025)

    assert df.loc[0, "geography_code"] == "E01000001"  # 2021 LSOA
    assert df.loc[0, "nation"] == "E"
    assert df.loc[0, "imd_decile"] == 8
    assert df.loc[0, "imd_rank"] == 26525
    # All seven domains surfaced as score + rank + decile.
    for domain in [
        "income",
        "employment",
        "education",
        "health",
        "crime",
        "housing",
        "living_environment",
    ]:
        assert f"{domain}_score" in df.columns
        assert f"{domain}_rank" in df.columns
        assert f"{domain}_decile" in df.columns
    # Rank values land in the right columns.
    assert df.loc[0, "income_rank"] == 9001
    assert df.loc[0, "living_environment_rank"] == 9007
    # Population denominator surfaced for per-capita work.
    assert df.loc[0, "population"] == 1523


@mock.patch("uk_open_data._http.requests.get")
def test_england_defaults_to_2025(mock_get):
    resp = mock.MagicMock()
    resp.raise_for_status = mock.MagicMock()
    resp.text = _ENGLAND_2025_CSV
    mock_get.return_value = resp

    # No year -> England resolves to the latest (2025), with domain columns.
    df = load_imd(nation="England")

    assert "income_decile" in df.columns  # 2025 schema, not the composite
    assert df.loc[0, "geography_code"] == "E01000001"


@mock.patch("uk_open_data._http.requests.get")
def test_uk_defaults_to_composite(mock_get):
    mock_get.return_value = _mock_get()

    # No year, UK-wide -> composite (no UK 2025 exists).
    df = load_imd()

    assert "nation_decile" in df.columns  # composite schema
    assert len(df) == 4


def test_year_2025_uk_wide_raises():
    with pytest.raises(ValueError, match="composite"):
        load_imd(nation="UK", year=2025)


def test_year_2025_scotland_raises_no_release():
    with pytest.raises(ValueError, match="No 2025 deprivation index"):
        load_imd(nation="Scotland", year=2025)


# WIMD 2025 as StatsWales serves it: a long table, one row per area, measure
# and domain. The last rows are a local authority and a quintile, which are
# not read.
_WIMD_2025_CSV = (
    "Data values,Data description,Area code,Area name,Domain,Notes\n"
    "1,Rank,W01000240,Rhyl West 2,WIMD,\n"
    "1,Decile,W01000240,Rhyl West 2,WIMD,\n"
    "3,Rank,W01000240,Rhyl West 2,Income,\n"
    "1,Decile,W01000240,Rhyl West 2,Income,\n"
    "12,Rank,W01000241,Rhyl West 3,WIMD,\n"
    "1,Decile,W01000241,Rhyl West 3,WIMD,\n"
    "1500,Rank,W01001741,Ely 5,WIMD,\n"
    "8,Decile,W01001741,Ely 5,WIMD,\n"
    "2,Rank,W06000004,Denbighshire,WIMD,Not available\n"
    "1,Quintile,W01000240,Rhyl West 2,WIMD,\n"
)
# The dataset's list of areas: each local authority with its neighbourhoods.
_WIMD_2025_FILTERS = (
    '[{"factTableColumn": "Areacode_pub", "columnName": "Area name", "values": ['
    '{"reference": "W06000004", "description": "Denbighshire", "children": ['
    '{"reference": "W01000240", "description": "Rhyl West 2"},'
    '{"reference": "W01000241", "description": "Rhyl West 3"}]},'
    '{"reference": "W06000015", "description": "Cardiff", "children": ['
    '{"reference": "W01001741", "description": "Ely 5"}]}]}]'
)
# Mid-2022 residents from Nomis, as it answers with the columns asked for.
_WALES_RESIDENTS_CSV = (
    '"GEOGRAPHY_CODE","OBS_VALUE"\n'
    '"W01000240",1745\n'
    '"W01000241",1602\n'
    '"W01001741",2210\n'
)


def _statswales_and_nomis(url, **kwargs):
    """Answer as StatsWales and Nomis would, by the address asked for."""
    if "nomisweb" in url:
        text = _WALES_RESIDENTS_CSV
    elif url.endswith("/filters"):
        text = _WIMD_2025_FILTERS
    else:
        text = _WIMD_2025_CSV
    return mock.MagicMock(status_code=200, text=text)


@mock.patch("uk_open_data._http.requests.get", side_effect=_statswales_and_nomis)
def test_wales_2025_has_the_columns_england_has(mock_get):
    wales = load_imd(nation="Wales")

    # The columns England's 2025 index has that an analysis reads.
    assert {
        "geography_code",
        "geography_name",
        "lad_code",
        "lad_name",
        "imd_rank",
        "imd_decile",
        "population",
        "nation",
    } <= set(wales.columns)
    assert list(wales["geography_code"]) == ["W01000240", "W01000241", "W01001741"]
    rhyl = wales.iloc[0]
    assert rhyl["geography_name"] == "Rhyl West 2"
    assert (rhyl["lad_code"], rhyl["lad_name"]) == ("W06000004", "Denbighshire")
    assert (rhyl["imd_rank"], rhyl["imd_decile"]) == (1, 1)
    assert (rhyl["income_rank"], rhyl["income_decile"]) == (3, 1)
    assert rhyl["population"] == 1745
    assert rhyl["nation"] == "W"
    ely = wales.iloc[2]
    assert (ely["lad_name"], ely["imd_decile"], ely["population"]) == (
        "Cardiff",
        8,
        2210,
    )


def test_wales_2025_can_be_kept_and_read_back():
    with mock.patch(
        "uk_open_data._http.requests.get", side_effect=_statswales_and_nomis
    ):
        fetched = load_imd(nation="Wales", year=2025)
    keep_imd(fetched, "invented for a test.", year=2025, nation="Wales")
    imd_api._CACHE.clear()

    with mock.patch("uk_open_data._http.requests.get") as mock_get:
        kept = load_imd(nation="Wales")

    mock_get.assert_not_called()
    assert list(kept["geography_code"]) == ["W01000240", "W01000241", "W01001741"]
    assert list(kept["population"]) == [1745, 1602, 2210]
    assert list(kept["lad_name"]) == ["Denbighshire", "Denbighshire", "Cardiff"]
    assert kept_imd_note(2025, "Wales") == "invented for a test."


def test_unknown_year_raises():
    with pytest.raises(ValueError, match="England IoD is available for year=2019"):
        load_imd(nation="England", year=2024)


def test_wales_2025_without_residents_is_an_error() -> None:
    """Neighbourhoods with no residents would read as nobody living there."""

    def nomis_has_none(url: str, **kwargs: object) -> mock.MagicMock:
        if "nomisweb" in url:
            return mock.MagicMock(
                status_code=200, text='"GEOGRAPHY_CODE","OBS_VALUE"\n'
            )
        return _statswales_and_nomis(url, **kwargs)

    with (
        mock.patch("uk_open_data._http.requests.get", side_effect=nomis_has_none),
        pytest.raises(ValueError, match="no residents for 3 of the 3 neighbourhoods"),
    ):
        load_imd(nation="Wales")


# England IoD 2019: official, on 2011 LSOAs.
_ENGLAND_2019_CSV = (
    "LSOA code (2011),LSOA name (2011),"
    "Local Authority District code (2019),Local Authority District name (2019),"
    f"Index of Multiple Deprivation (IMD) Score,"
    f"Index of Multiple Deprivation (IMD) {_RANK},"
    f"Index of Multiple Deprivation (IMD) {_DEC},"
    f"Income Score (rate),Income {_RANK},Income {_DEC},"
    f"Employment Score (rate),Employment {_RANK},Employment {_DEC},"
    f'"Education, Skills and Training Score",'
    f'"Education, Skills and Training {_RANK}",'
    f'"Education, Skills and Training {_DEC}",'
    f"Health Deprivation and Disability Score,"
    f"Health Deprivation and Disability {_RANK},"
    f"Health Deprivation and Disability {_DEC},"
    f"Crime Score,Crime {_RANK},Crime {_DEC},"
    f"Barriers to Housing and Services Score,"
    f"Barriers to Housing and Services {_RANK},"
    f"Barriers to Housing and Services {_DEC},"
    f"Living Environment Score,Living Environment {_RANK},Living Environment {_DEC},"
    "Total population: mid 2015 (excluding prisoners)\n"
    "E01000001,City of London 001A,E09000001,City of London,"
    "8.7,26525,8,"
    "0.013,9001,9,0.02,9002,8,0.1,9003,7,0.2,9004,6,"
    "0.3,9005,5,0.4,9006,4,0.5,9007,3,"
    "1500\n"
)


@mock.patch("uk_open_data._http.requests.get")
def test_england_2019_official_on_2011_lsoas(mock_get):
    resp = mock.MagicMock()
    resp.raise_for_status = mock.MagicMock()
    resp.text = _ENGLAND_2019_CSV
    mock_get.return_value = resp

    df = load_imd(nation="England", year=2019)

    assert df.loc[0, "geography_code"] == "E01000001"  # 2011 LSOA
    assert df.loc[0, "nation"] == "E"
    assert df.loc[0, "imd_decile"] == 8
    assert df.loc[0, "income_rank"] == 9001  # domains + ranks present
    assert df.loc[0, "population"] == 1500  # mid-2015 denominator


# --- a copy of the English index kept on this machine ----------------------

# Two invented neighbourhoods with only the columns a kept copy must have.
_KEPT_ROWS = [
    {
        "geography_code": "E01000001",
        "geography_name": "Lewisham 001A",
        "lad_code": "E09000023",
        "lad_name": "Lewisham",
        "imd_decile": 2,
        "population": 1500,
    },
    {
        "geography_code": "E01000002",
        "geography_name": "Lewisham 001B",
        "lad_code": "E09000023",
        "lad_name": "Lewisham",
        "imd_decile": 7,
        "population": 1700,
    },
]


@mock.patch("uk_open_data._http.requests.get")
def test_kept_index_is_read_in_place_of_the_download(mock_get):
    assert imd_path() is None
    assert kept_imd_note() is None
    path = keep_imd(_KEPT_ROWS, note="invented for a test.")
    assert imd_path() == path
    assert kept_imd_note() == "invented for a test."

    df = load_imd(nation="England")

    mock_get.assert_not_called()
    assert df["geography_code"].tolist() == ["E01000001", "E01000002"]
    assert df["imd_decile"].tolist() == [2, 7]
    assert df["nation"].tolist() == ["E", "E"]
    # Every column the download gives is there, empty where the copy has none.
    assert "income_decile" in df.columns
    assert df["income_decile"].isna().all()


def test_a_frame_can_be_kept_and_a_missing_number_stays_missing():
    frame = pd.DataFrame(_KEPT_ROWS).assign(imd_rank=[10.0, float("nan")])
    keep_imd(frame, note="invented for a test.")
    df = load_imd(nation="England", year=2025)
    assert df["imd_rank"].tolist()[0] == 10
    assert df["imd_rank"].isna().tolist() == [False, True]


def test_changing_a_loaded_table_does_not_change_the_next_one():
    keep_imd(_KEPT_ROWS, note="invented for a test.")
    first = load_imd(nation="England")
    first.loc[0, "imd_decile"] = 10
    assert load_imd(nation="England")["imd_decile"].tolist() == [2, 7]


@mock.patch("uk_open_data._http.requests.get")
def test_kept_index_is_for_one_year_and_a_url_goes_round_it(mock_get):
    resp = mock.MagicMock()
    resp.raise_for_status = mock.MagicMock()
    resp.text = _ENGLAND_2025_CSV
    mock_get.return_value = resp
    keep_imd(_KEPT_ROWS, note="invented for a test.", year=2019)
    assert imd_path(2019) is not None
    assert imd_path(2025) is None

    # 2025 has no copy, so it is downloaded.
    assert "E01000001" in load_imd(nation="England")["geography_code"].tolist()
    assert mock_get.call_count == 1
    # 2019 has a copy. Giving a url asks for the download all the same.
    assert len(load_imd(nation="England", year=2019)) == 2
    assert mock_get.call_count == 1


@mock.patch("uk_open_data._http.requests.get")
def test_index_can_be_downloaded_and_kept(mock_get):
    resp = mock.MagicMock()
    resp.raise_for_status = mock.MagicMock()
    resp.text = _ENGLAND_2025_CSV
    mock_get.return_value = resp

    path = download_imd()

    assert path == imd_path(2025)
    assert kept_imd_note().startswith("fetched from gov.uk on ")
    imd_api._CACHE.clear()
    df = load_imd(nation="England")
    assert mock_get.call_count == 1
    assert df.loc[0, "geography_code"] == "E01000001"
    assert "income_decile" in df.columns


def test_the_note_of_a_copy_that_was_loaded_does_not_read_the_file_again():
    keep_imd(_KEPT_ROWS, note="invented for a test.")
    load_imd(nation="England")
    with mock.patch("uk_open_data.imd.api.read_kept") as read:
        assert kept_imd_note() == "invented for a test."
    read.assert_not_called()
    # A copy kept again is read again.
    keep_imd(_KEPT_ROWS, note="invented again.")
    assert kept_imd_note() == "invented again."


def test_keeping_needs_the_main_columns_and_a_real_release():
    short = [{"geography_code": "E01000001", "imd_decile": 2}]
    with pytest.raises(ValueError, match="needs these columns too: geography_name"):
        keep_imd(short, note="invented for a test.")
    with pytest.raises(ValueError, match="needs these columns too"):
        keep_imd([], note="invented for a test.")
    with pytest.raises(ValueError, match="list of row dictionaries"):
        keep_imd([_KEPT_ROWS[0], "not a row"], note="invented for a test.")
    with pytest.raises(ValueError, match="year=2019 or year=2025"):
        keep_imd(_KEPT_ROWS, note="invented for a test.", year=2015)
    with pytest.raises(ValueError, match="year=2019 or year=2025"):
        download_imd(2015)


def test_a_kept_file_that_holds_something_else_is_an_error():
    path = keep_imd(_KEPT_ROWS, note="invented for a test.")
    path.write_text('{"format": "kindtech-imd-1", "note": "x"}', encoding="utf-8")
    with pytest.raises(ValueError, match="does not hold the English index"):
        load_imd(nation="England")
    path.write_text("not json", encoding="utf-8")
    with pytest.raises(ValueError):
        kept_imd_note()
