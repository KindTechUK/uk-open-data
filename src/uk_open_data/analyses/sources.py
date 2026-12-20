"""Published sources that analyses rest on, described once so they can be reused.

A result cites each by its id. :mod:`uk_open_data.analyses.datasets` lists
every dataset the package loads, with these as their sources.
"""

from __future__ import annotations

from dataclasses import replace

from uk_open_data.analyses._model import Source
from uk_open_data.areas.api import (
    CODES_YEAR,
    LOOKUPS_EDITION,
    SOURCE_EDITION,
    SOURCE_PAGE,
)
from uk_open_data.asylum.api import DATA_TABLES_PAGE as ASYLUM_PAGE
from uk_open_data.connectivity.api import CONNECTIVITY_PAGE
from uk_open_data.crime.api import DATASET_PAGE as CRIME_PAGE
from uk_open_data.education.api import API_DOCS
from uk_open_data.fuel_poverty.api import RELEASE_PAGE as FUEL_POVERTY_PAGE
from uk_open_data.homelessness.api import LIVE_TABLES_PAGE
from uk_open_data.homelessness.wales import DATASET_PAGE as WALES_HOMELESSNESS_PAGE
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
from uk_open_data.low_income.api import COLLECTION_PAGE
from uk_open_data.ons._catalog import find_tables
from uk_open_data.ons.api import NOMIS_BASE_URL
from uk_open_data.postcodes.api import POSTCODES_BASE_URL
from uk_open_data.postcodes.offline import (
    SOURCE_NAME,
    SOURCE_URL,
    postcode_table_info,
)
from uk_open_data.rural_urban.api import RURAL_URBAN_PAGE
from uk_open_data.vaccinations.api import (
    COLLECTION_PAGE as VACCINATIONS_PAGE,
)

# The 2021 Census tables the analyses read from Nomis.
CENSUS_UNEMPLOYMENT = "NM_2124_1"  # RM024, economic activity status by sex by age
CENSUS_SEX = "NM_2028_1"  # TS008, sex
CENSUS_ETHNIC_GROUP = "NM_2041_1"  # TS021, ethnic group
CENSUS_DISABILITY = "NM_2056_1"  # TS038, disability
CENSUS_DEPRIVATION = "NM_2031_1"  # TS011, households by deprivation dimensions
CENSUS_OCCUPANCY = "NM_2128_1"  # RM028, ethnic group by occupancy rating (bedrooms)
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


def installed_postcode_lookup() -> Source:
    """Describe the ONS postcode lookup the table on this machine was built from.

    ONS has renamed the lookup, so the title is the one its edition had.

    Raises:
        PostcodeTableError: If no postcode table is installed.
    """
    info = postcode_table_info()
    lookup = ons_postcode_lookup(str(info["edition"]), tuple(info["attribution"]))
    return replace(lookup, name=str(info["source"]))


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


def nomis_id(dataset_id: str) -> str:
    """Return the id a result cites a Nomis table by, such as ``nomis-nm_2028_1``."""
    return f"nomis-{dataset_id.lower()}"


def nomis_table(dataset_id: str, used_for: str) -> Source:
    """Describe a table read from Nomis, named as Nomis lists it."""
    listed = [table for table in find_tables() if table["id"] == dataset_id]
    name = listed[0]["name"] if listed else dataset_id
    collection = (listed[0].get("sourceName") or "") if listed else ""
    return Source(
        id=nomis_id(dataset_id),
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

ONS_RURAL_URBAN_2021 = Source(
    id="ons-rural-urban-2021",
    name="Rural Urban Classification (2021) of Lower layer Super Output Areas",
    publisher="Office for National Statistics, Open Geography Portal",
    url=RURAL_URBAN_PAGE,
    licence=OGL,
    edition="2021, on 2021 neighbourhoods",
    used_for=(
        "Whether each neighbourhood is urban, larger rural or smaller rural, "
        "and nearer to or further from a major town or city."
    ),
    attribution=(_BOUNDARY_ATTRIBUTION[0],),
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

WELSH_GOVERNMENT_HOMELESSNESS = Source(
    id="welsh-government-homelessness",
    name=(
        "Households for which assistance has been provided by outcome "
        "(Housing (Wales) Act 2014)"
    ),
    publisher="Welsh Government, through StatsWales",
    url=WALES_HOMELESSNESS_PAGE,
    licence=OGL,
    edition="Yearly, by financial year. A result names the year it used",
    used_for=(
        "Households helped under the homelessness prevention and relief "
        "duties, in each council in Wales."
    ),
)

DESNZ_FUEL_POVERTY = Source(
    id="desnz-fuel-poverty",
    name="Sub-regional fuel poverty statistics",
    publisher="Department for Energy Security and Net Zero",
    url=FUEL_POVERTY_PAGE,
    licence=OGL,
    edition=(
        "Yearly, Official Statistics in Development. A result names the year it used"
    ),
    used_for="Households, and households in fuel poverty, in each council.",
)

DWP_CHILDREN_LOW_INCOME = Source(
    id="dwp-children-low-income",
    name="Children in low income families: local area statistics",
    publisher="Department for Work and Pensions",
    url=COLLECTION_PAGE,
    licence=OGL,
    edition="Yearly, by financial year. A result names the year it used",
    used_for=(
        "Children under 16 in relative low income families, before and after "
        "housing costs, in each council."
    ),
)

HOME_OFFICE_ASYLUM_SUPPORT = Source(
    id="home-office-asylum-support",
    name=(
        "Immigration system statistics: asylum seekers in receipt of support "
        "by local authority (table Asy_D11)"
    ),
    publisher="Home Office",
    url=ASYLUM_PAGE,
    licence=OGL,
    edition="Quarterly. A result names the date it used",
    used_for="People seeking asylum on Home Office support in each council.",
)

UKHSA_CHILDHOOD_VACCINATIONS = Source(
    id="ukhsa-childhood-vaccinations",
    name="Childhood vaccination coverage statistics (COVER programme)",
    publisher="UK Health Security Agency",
    url=VACCINATIONS_PAGE,
    licence=OGL,
    edition="Yearly, April to March. A result names the year it used",
    used_for=(
        "Children who reached 12 months, 24 months and 5 years old, and those "
        "vaccinated with each routine vaccine by then, in each upper-tier council."
    ),
)

ONS_POLICE_RECORDED_CRIME = Source(
    id="ons-police-recorded-crime",
    name="Crime in England and Wales: Police Force Area data tables",
    publisher="Office for National Statistics, from Home Office police recorded crime",
    url=CRIME_PAGE,
    licence=OGL,
    edition="Quarterly, for the latest year. A result names the year it used",
    used_for=(
        "Offences recorded by the police, of each kind, in each community safety "
        "partnership."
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

ONS_LOCAL_AUTHORITY_LOOKUPS = Source(
    id="ons-local-authority-lookups",
    name=(
        "Local authority to county, community safety partnership, police force "
        "area, combined authority and region lookups, with 2021 Census residents"
    ),
    publisher="Office for National Statistics, Open Geography Portal and Nomis",
    url=GEOPORTAL,
    licence=OGL,
    edition=LOOKUPS_EDITION,
    used_for=(
        "The county, community safety partnership and police force area each "
        "council is in, and how many of its residents live in each, to share "
        "figures published for those areas among councils. With the combined "
        "authorities and regions, they name the councils in a wider area."
    ),
)
LIEUTENANCIES_ACT = Source(
    id="lieutenancies-act-1997",
    name="Lieutenancies Act 1997, Schedule 1: the counties of England",
    publisher="The National Archives, legislation.gov.uk",
    url="https://www.legislation.gov.uk/ukpga/1997/23/schedule/1",
    licence=OGL,
    edition="As amended to 18 March 2022",
    used_for=(
        "The councils in each of England's ceremonial counties, such as "
        "Berkshire, to name the councils in a wider area."
    ),
)

DFE_EDUCATION_STATISTICS = Source(
    id="dfe-education-statistics",
    name="Explore education statistics API",
    publisher="Department for Education",
    url=API_DOCS,
    licence=OGL,
    edition="Live service. The newest version of each data set on the day of the run",
    used_for=(
        "Figures on pupils, schools and children's services in each area of "
        "England, such as absence, attainment and special educational needs."
    ),
)
