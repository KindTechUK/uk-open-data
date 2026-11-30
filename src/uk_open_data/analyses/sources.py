"""Published sources that analyses rest on, described once so they can be reused.

:func:`list_datasets` lists every dataset the package loads: how a result
cites it, the data.gov.uk topic it belongs under, the kind of area its figures
are for, the nations it covers and the analyses that use it.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from uk_open_data._nations import NATIONS
from uk_open_data.analyses._model import Source
from uk_open_data.areas.api import CODES_YEAR, SOURCE_EDITION, SOURCE_PAGE
from uk_open_data.connectivity.api import CONNECTIVITY_PAGE
from uk_open_data.homelessness.api import LIVE_TABLES_PAGE
from uk_open_data.imd.api import (
    COMPOSITE_IMD_URL,
    ENGLAND_IMD_2019_URL,
    ENGLAND_IMD_2025_URL,
    NI_NIMDM_2017_URL,
    POPULATION_YEAR,
    SCOTLAND_SIMD_2020_URL,
    SMALL_AREA_POPULATION,
    WALES_WIMD_2019_URL,
    WALES_WIMD_2025_PAGE,
)
from uk_open_data.ons._catalog import find_tables
from uk_open_data.ons.api import NOMIS_BASE_URL
from uk_open_data.postcodes.api import POSTCODES_BASE_URL
from uk_open_data.postcodes.offline import (
    ATTRIBUTION,
    PUBLISHED_TABLE,
    SOURCE_NAME,
    SOURCE_URL,
)

# The 2021 Census tables the analyses read from Nomis.
CENSUS_UNEMPLOYMENT = "NM_2124_1"  # RM024, economic activity status by sex by age
CENSUS_SEX = "NM_2028_1"  # TS008, sex
CENSUS_ETHNIC_GROUP = "NM_2041_1"  # TS021, ethnic group
# The neighbourhoods whose centres place each site. The local authorities'
# centres are those of today's council codes (CODES_YEAR).
NEIGHBOURHOOD_YEAR = 2021
# The month of the local authorities' outlines and centres: December.
OUTLINES_MONTH = "DEC"
OGL = "Open Government Licence v3.0"
GEOPORTAL = "https://geoportal.statistics.gov.uk/"
_BOUNDARY_ATTRIBUTION = (
    "Source: Office for National Statistics licensed under the Open Government "
    "Licence v.3.0",
    "Contains OS data © Crown copyright and database right {year}",
)

# Said in the working when figures were read from a copy kept on this machine.
KEPT_COPY_USED = "A copy kept on this machine was used, so nothing was fetched."


def kept_copy(source: Source, note: str) -> Source:
    """Cite ``source`` as read from a copy kept on this machine.

    Args:
        source: The published source the copy was taken from.
        note: Where the copy came from, as it was kept with the copy.
    """
    return replace(
        source, edition=f"{source.edition}. A copy kept on this machine, {note}"
    )


IOD_2025 = Source(
    id="iod-2025",
    name="English Indices of Deprivation 2025 (File 7)",
    publisher="Ministry of Housing, Communities and Local Government",
    url=ENGLAND_IMD_2025_URL,
    licence=OGL,
    edition="2025, on 2021 neighbourhoods, with mid-2022 population",
    used_for="Deprivation decile, local authority and residents of each area.",
)

IOD_2019 = Source(
    id="iod-2019",
    name="English Indices of Deprivation 2019 (File 7)",
    publisher="Ministry of Housing, Communities and Local Government",
    url=ENGLAND_IMD_2019_URL,
    licence=OGL,
    edition="2019, on 2011 neighbourhoods, with mid-2015 population",
    used_for="Deprivation decile, local authority and residents of each area.",
)

WIMD_2025 = Source(
    id="wimd-2025",
    name=(
        "Welsh Index of Multiple Deprivation (WIMD) 2025: index and domain "
        "ranks and groups, for Lower layer Super Output Areas"
    ),
    publisher="Welsh Government, through StatsWales",
    url=WALES_WIMD_2025_PAGE,
    licence=OGL,
    edition="2025, on 2021 neighbourhoods",
    used_for="Deprivation decile and local authority of each area.",
)

POSTCODES_IO = Source(
    id="postcodes-io",
    name="postcodes.io",
    publisher="postcodes.io, built on the ONS Postcode Directory",
    url=POSTCODES_BASE_URL.replace("api.", ""),
    licence=OGL,
    edition="Live service on the day of the run",
    used_for="Finding the neighbourhood each postcode is in.",
)


def ons_postcode_lookup(edition: str, attribution: tuple[str, ...]) -> Source:
    """Describe the ONS postcode lookup behind the table on this machine."""
    return Source(
        id="ons-postcode-lookup",
        name=SOURCE_NAME,
        publisher="Office for National Statistics",
        url=SOURCE_URL,
        licence=OGL,
        edition=edition,
        used_for="Finding the neighbourhood each postcode is in.",
        attribution=attribution,
    )


def nomis_table(dataset_id: str, used_for: str) -> Source:
    """Describe a table read from Nomis, named as Nomis lists it."""
    listed = [table for table in find_tables() if table["id"] == dataset_id]
    name = listed[0]["name"] if listed else dataset_id
    collection = (listed[0].get("sourceName") or "") if listed else ""
    return Source(
        id=f"nomis-{dataset_id.lower()}",
        name=f"{name} ({dataset_id})",
        publisher="Office for National Statistics, through Nomis",
        url=f"{NOMIS_BASE_URL}/dataset/{dataset_id}.def.sdmx.json",
        licence=OGL,
        edition=(
            "Census 2021, taken on 21 March 2021"
            if collection.startswith("census_2021")
            else "The latest period Nomis held on the day of the run"
        ),
        used_for=used_for,
    )


WALES_RESIDENTS = replace(
    nomis_table(SMALL_AREA_POPULATION, "Residents of each area."),
    edition=f"Mid-{POPULATION_YEAR} estimates, 2021-based",
)


LOCAL_AUTHORITY_CENTRES = Source(
    id="ons-local-authority-centres",
    name=f"Local Authority Districts (December {CODES_YEAR}) Boundaries UK",
    publisher="Office for National Statistics, Open Geography Portal",
    url=GEOPORTAL,
    licence=OGL,
    edition=f"December {CODES_YEAR}",
    used_for="The centre of each local authority, to measure distance from.",
    attribution=tuple(line.format(year=CODES_YEAR) for line in _BOUNDARY_ATTRIBUTION),
)

NEIGHBOURHOOD_CENTRES = Source(
    id="ons-neighbourhood-centres-2021",
    name="Lower layer Super Output Areas (December 2021) Boundaries EW",
    publisher="Office for National Statistics, Open Geography Portal",
    url=GEOPORTAL,
    licence=OGL,
    edition="December 2021",
    used_for="The centre of the neighbourhood each site is in.",
    attribution=tuple(
        line.format(year=NEIGHBOURHOOD_YEAR) for line in _BOUNDARY_ATTRIBUTION
    ),
)

UK_COMPOSITE_IMD = Source(
    id="mysociety-composite-uk-imd",
    name="Composite UK Index of Multiple Deprivation",
    publisher="mySociety",
    url=COMPOSITE_IMD_URL,
    licence="Creative Commons Attribution 4.0",
    edition="Built from the four nations' indices of 2017 to 2020",
    used_for="Comparing deprivation across the four nations on one scale.",
)

WIMD_2019 = Source(
    id="wimd-2019",
    name="Welsh Index of Multiple Deprivation 2019",
    publisher="Welsh Government",
    url=WALES_WIMD_2019_URL,
    licence=OGL,
    edition="2019, on 2011 neighbourhoods",
    used_for="Deprivation rank of each neighbourhood in Wales.",
)

SIMD_2020 = Source(
    id="simd-2020",
    name="Scottish Index of Multiple Deprivation 2020",
    publisher="Scottish Government",
    url=SCOTLAND_SIMD_2020_URL,
    licence=OGL,
    edition="2020 version 2, on 2011 data zones",
    used_for="Deprivation rank of each data zone in Scotland.",
)

NIMDM_2017 = Source(
    id="nimdm-2017",
    name="Northern Ireland Multiple Deprivation Measure 2017",
    publisher="Northern Ireland Statistics and Research Agency",
    url=NI_NIMDM_2017_URL,
    licence=OGL,
    edition="2017, on 2001 super output areas",
    used_for="Deprivation rank of each super output area in Northern Ireland.",
)

DFT_CONNECTIVITY_2025 = Source(
    id="dft-connectivity-2025",
    name="Transport connectivity metric",
    publisher="Department for Transport",
    url=CONNECTIVITY_PAGE,
    licence=OGL,
    edition="2025, on 2021 neighbourhoods, for journeys in October to December 2024",
    used_for=(
        "How easily people in each area can reach work, education, healthcare, "
        "shops and leisure, by walking, cycling, public transport and driving."
    ),
)

MHCLG_HOMELESSNESS = Source(
    id="mhclg-homelessness",
    name="Statutory homelessness: detailed local authority-level tables",
    publisher="Ministry of Housing, Communities and Local Government",
    url=LIVE_TABLES_PAGE,
    licence=OGL,
    edition="Quarterly. A result names the quarter it used",
    used_for=(
        "Households owed a homelessness duty, and households in temporary "
        "accommodation, in each council."
    ),
)


ONS_CODE_HISTORY = Source(
    id="ons-code-history",
    name="Code History Database, with local authority names and codes",
    publisher="Office for National Statistics, Open Geography Portal",
    url=SOURCE_PAGE,
    licence=OGL,
    edition=SOURCE_EDITION,
    used_for=(
        f"The codes councils had before, to bring figures to the {CODES_YEAR} "
        "codes, which are today's."
    ),
)

# --- the list of datasets ---------------------------------------------------


@dataclass(frozen=True)
class Dataset:
    """A published dataset the package loads.

    Attributes:
        source: The published source. A result cites it by the same
            ``source.id``, with words of its own for what it was used for, and
            with the edition of any copy kept on the machine.
        topic: The data.gov.uk collection it belongs under, by the key in its
            address, such as ``people`` for
            https://www.data.gov.uk/collections/people: one of ``people``,
            ``business-and-economy``, ``environment``,
            ``government-and-parliament``, ``land-and-property`` or
            ``transport``.
        area: The kind of area its figures are given for, with its edition.
        nations: The nations the package reads it for, as ``E``, ``W``, ``S``
            and ``N``.
        used_by: The ids of the analyses that can cite it. Empty for a
            dataset that only a loader offers.
    """

    source: Source
    topic: str
    area: str
    nations: tuple[str, ...]
    used_by: tuple[str, ...] = ()


_NEED = ("need-reach", "provision-gap", "access-distance")
_EVERY_ANALYSIS = ("reach-deprivation", "who-we-miss", *_NEED)
# The census tables are published for the local authorities of 2023. The
# centres, and the figures that give today's codes, are for today's councils.
_LOCAL_AUTHORITIES = "Local authority districts (2023)"
_TODAYS_COUNCILS = f"Local authority districts ({CODES_YEAR})"
_NEIGHBOURHOODS = "Lower layer Super Output Areas (2021)"
_ENGLAND_AND_WALES = ("E", "W")
_EVERY_NATION = tuple(NATIONS)
# The year in the credit lines of the postcode table this version publishes.
_TABLE_EDITION = (PUBLISHED_TABLE or {}).get("edition", "")
_TABLE_CREDIT = tuple(
    line.format(year=_TABLE_EDITION.rsplit(" ", 1)[-1]) for line in ATTRIBUTION
)

DATASETS = (
    Dataset(IOD_2025, "people", _NEIGHBOURHOODS, ("E",), ("reach-deprivation",)),
    Dataset(WIMD_2025, "people", _NEIGHBOURHOODS, ("W",), ("reach-deprivation",)),
    Dataset(
        WALES_RESIDENTS,
        "people",
        _NEIGHBOURHOODS,
        ("W",),
        ("reach-deprivation",),
    ),
    Dataset(
        nomis_table(CENSUS_UNEMPLOYMENT, "Unemployed people in each local authority."),
        "business-and-economy",
        _LOCAL_AUTHORITIES,
        _ENGLAND_AND_WALES,
        _NEED,
    ),
    Dataset(
        nomis_table(CENSUS_SEX, "Residents of each local authority, by sex."),
        "people",
        _LOCAL_AUTHORITIES,
        _ENGLAND_AND_WALES,
        (*_NEED, "who-we-miss"),
    ),
    Dataset(MHCLG_HOMELESSNESS, "people", _TODAYS_COUNCILS, ("E",), _NEED),
    Dataset(
        nomis_table(
            CENSUS_ETHNIC_GROUP, "Residents of each local authority, by ethnic group."
        ),
        "people",
        _LOCAL_AUTHORITIES,
        _ENGLAND_AND_WALES,
        ("who-we-miss",),
    ),
    Dataset(
        POSTCODES_IO,
        "land-and-property",
        "Postcodes",
        _EVERY_NATION,
        _EVERY_ANALYSIS,
    ),
    Dataset(
        ons_postcode_lookup(_TABLE_EDITION, _TABLE_CREDIT),
        "land-and-property",
        "Postcodes",
        _ENGLAND_AND_WALES,
        _EVERY_ANALYSIS,
    ),
    Dataset(
        LOCAL_AUTHORITY_CENTRES,
        "environment",
        _TODAYS_COUNCILS,
        _ENGLAND_AND_WALES,
        ("access-distance",),
    ),
    Dataset(
        NEIGHBOURHOOD_CENTRES,
        "environment",
        _NEIGHBOURHOODS,
        _ENGLAND_AND_WALES,
        ("access-distance",),
    ),
    Dataset(
        UK_COMPOSITE_IMD,
        "people",
        "Neighbourhoods, data zones and super output areas",
        _EVERY_NATION,
    ),
    Dataset(IOD_2019, "people", "Lower layer Super Output Areas (2011)", ("E",)),
    Dataset(WIMD_2019, "people", "Lower layer Super Output Areas (2011)", ("W",)),
    Dataset(SIMD_2020, "people", "Data zones (2011)", ("S",)),
    Dataset(NIMDM_2017, "people", "Super output areas (2001)", ("N",)),
    Dataset(DFT_CONNECTIVITY_2025, "transport", _NEIGHBOURHOODS, _ENGLAND_AND_WALES),
    Dataset(
        ONS_CODE_HISTORY,
        "government-and-parliament",
        "Local authorities, by every year's codes",
        _EVERY_NATION,
        (*_NEED, "who-we-miss"),
    ),
)


def list_datasets() -> list[Dataset]:
    """Return every dataset the package loads, analyses' sources first."""
    return list(DATASETS)
