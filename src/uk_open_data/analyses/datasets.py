"""Every dataset the package loads, and how each is kept on this machine.

:func:`list_datasets` lists them: how a result cites each one, the data.gov.uk
topic it belongs under, the kind of area its figures are for, the nations it
covers and the analyses that use it. :func:`download_datasets` keeps the ones
the analyses use, so a server runs without the network.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

from uk_open_data._nations import NATIONS
from uk_open_data.analyses._centres import _LEVELS, download_centres
from uk_open_data.analyses._model import Source
from uk_open_data.analyses._need import (
    MEASURES,
    clear_need_cache,
    download_need_figures,
    keep_fetched_need_figures,
)
from uk_open_data.analyses._steps import ENGLAND_AND_WALES
from uk_open_data.analyses.sources import (
    CENSUS_DEPRIVATION,
    CENSUS_DISABILITY,
    CENSUS_ETHNIC_GROUP,
    CENSUS_OCCUPANCY,
    CENSUS_SEX,
    CENSUS_UNEMPLOYMENT,
    DESNZ_FUEL_POVERTY,
    DFE_EDUCATION_STATISTICS,
    DFT_CONNECTIVITY_2025,
    DWP_CHILDREN_LOW_INCOME,
    HOME_OFFICE_ASYLUM_SUPPORT,
    IOD_2019,
    IOD_2025,
    LIEUTENANCIES_ACT,
    LOCAL_AUTHORITY_CENTRES,
    MHCLG_HOMELESSNESS,
    NEIGHBOURHOOD_CENTRES,
    NIMDM_2017,
    ONS_CODE_HISTORY,
    ONS_LOCAL_AUTHORITY_LOOKUPS,
    ONS_POLICE_RECORDED_CRIME,
    ONS_RURAL_URBAN_2021,
    POSTCODES_IO,
    SIMD_2020,
    UK_COMPOSITE_IMD,
    UKHSA_CHILDHOOD_VACCINATIONS,
    WALES_RESIDENTS,
    WELSH_GOVERNMENT_HOMELESSNESS,
    WIMD_2019,
    WIMD_2025,
    nomis_id,
    nomis_table,
    ons_postcode_lookup,
)
from uk_open_data.analyses.who_we_miss import CHARACTERISTICS, download_residents
from uk_open_data.areas.api import CODES_YEAR
from uk_open_data.connectivity.api import download_connectivity
from uk_open_data.imd.api import download_imd
from uk_open_data.postcodes.offline import (
    ATTRIBUTION,
    PUBLISHED_TABLE,
    download_postcode_table,
    postcode_table_info,
    postcode_table_path,
)
from uk_open_data.rural_urban.api import download_rural_urban

logger = logging.getLogger(__name__)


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
        downloads: Each fetches part of the dataset, keeps it on this machine
            and returns the file written. Two datasets kept in one file share
            its download. Empty for a dataset that is not kept: a live
            service, a table that comes with the package, or one a loader only
            holds in memory.
    """

    source: Source
    topic: str
    area: str
    nations: tuple[str, ...]
    used_by: tuple[str, ...] = ()
    downloads: tuple[Callable[[], Path], ...] = field(
        default=(), repr=False, compare=False
    )


def download_datasets(
    ids: str | Iterable[str] | None = None,
) -> dict[str, list[Path]]:
    """Fetch datasets and keep them on this machine.

    The analyses then read the copies instead of the network, so a server or
    a demonstration works offline. Run this once when a server is built, and
    again when new figures are published. Only public figures are fetched.
    When a need is kept, the need figures held in memory are forgotten first,
    so they are fetched afresh, and a file that several needs come from is
    fetched once.
    The copies live in the data folder (see
    :func:`uk_open_data.postcodes.offline.data_dir`).

    Args:
        ids: The id of a dataset, or a list of them, as :func:`list_datasets`
            gives them. By default, every dataset an analysis uses that can be
            kept.

    Returns:
        The files written for each dataset, by its id.

    Raises:
        ValueError: If no id is given in a list, or an id is not a dataset that
            can be kept. Nothing is fetched then.
    """
    to_keep = _to_keep(ids)
    downloads = [download for dataset in to_keep for download in dataset.downloads]
    if any(isinstance(download, _NeedDownload) for download in downloads):
        clear_need_cache()
    # Two datasets kept in one file share its download, which runs once.
    written: dict[Callable[[], Path], Path] = {}
    kept: dict[str, list[Path]] = {}
    for dataset in to_keep:
        fresh = [download for download in dataset.downloads if download not in written]
        if fresh:
            logger.info("Fetching %s.", dataset.source.id)
        for download in fresh:
            written[download] = _run_with_others(download)
        kept[dataset.source.id] = [written[download] for download in dataset.downloads]
    return kept


def list_datasets() -> list[Dataset]:
    """Return every dataset the package loads, analyses' sources first."""
    return list(DATASETS)


def _to_keep(ids: str | Iterable[str] | None) -> list[Dataset]:
    """Return the datasets to keep, or say which ids cannot be kept."""
    keepable = {dataset.source.id: dataset for dataset in DATASETS if dataset.downloads}
    if ids is None:
        return [dataset for dataset in keepable.values() if dataset.used_by]
    wanted = [ids] if isinstance(ids, str) else list(ids)
    if not wanted:
        msg = "No dataset was named. Give None to keep every one an analysis uses."
        raise ValueError(msg)
    unknown = [id_ for id_ in wanted if id_ not in keepable]
    if unknown:
        msg = (
            f"No dataset that can be kept is called {', '.join(unknown)}. "
            f"These can be: {', '.join(keepable)}."
        )
        raise ValueError(msg)
    return [keepable[id_] for id_ in dict.fromkeys(wanted)]


def _run_with_others(download: Callable[[], Path]) -> Path:
    """Run a download as one of several, where needs share what is fetched.

    The need figures held in memory were forgotten when the run began, so a
    need keeps what a need before it fetched, and does not fetch it again.
    """
    if isinstance(download, _NeedDownload):
        return keep_fetched_need_figures(download.need)
    return download()


def _keep_postcode_table() -> Path:
    """Keep the postcode table this version publishes, unless it is installed.

    A table of another edition, such as one an earlier version installed, is
    replaced, so keeping the datasets again brings the table up to date.
    """
    installed = postcode_table_path()
    if installed is not None and postcode_table_info()["edition"] == _TABLE_EDITION:
        return installed
    return download_postcode_table(force=True)


def _kept_for_analyses(source: Source) -> tuple[Callable[[], Path], ...]:
    """Return a download for each need, group and level of centres from ``source``.

    They follow the analyses' own lists, so a new need, census group or level
    of centres is kept without changing the dataset's entry.
    """
    return (
        *(
            _NeedDownload(need)
            for need, measure in MEASURES.items()
            if measure.source.id == source.id
        ),
        *(
            partial(download_residents, key)
            for key, chosen in CHARACTERISTICS.items()
            if nomis_id(chosen.dataset) == source.id
        ),
        *(
            partial(download_centres, name)
            for name, level in _LEVELS.items()
            if level.source.id == source.id
        ),
    )


@dataclass(frozen=True)
class _NeedDownload:
    """Fetches a need's figures afresh and keeps them, when run on its own."""

    need: str

    def __call__(self) -> Path:
        return download_need_figures(self.need)


_NEED = ("need-reach", "provision-gap", "access-distance")
# The analyses that place people in neighbourhoods and read their residents
# from the indices of deprivation.
_NEIGHBOURHOOD_REACH = ("reach-deprivation", "reach-connectivity", "reach-rural-urban")
_EVERY_ANALYSIS = (*_NEIGHBOURHOOD_REACH, "who-we-miss", *_NEED)
# The census tables are published for the local authorities of 2023. The
# centres, and the figures that give today's codes, are for today's councils.
_LOCAL_AUTHORITIES = "Local authority districts (2023)"
_TODAYS_COUNCILS = f"Local authority districts ({CODES_YEAR})"
_NEIGHBOURHOODS = "Lower layer Super Output Areas (2021)"
_EVERY_NATION = tuple(NATIONS)
# The year in the credit lines of the postcode table this version publishes.
_TABLE_EDITION = (PUBLISHED_TABLE or {}).get("edition", "")
_TABLE_CREDIT = tuple(
    line.format(year=_TABLE_EDITION.rsplit(" ", 1)[-1]) for line in ATTRIBUTION
)

_UNEMPLOYMENT = nomis_table(
    CENSUS_UNEMPLOYMENT, "Unemployed people in each local authority."
)
_BY_SEX = nomis_table(CENSUS_SEX, "Residents of each local authority, by sex.")
_DEPRIVED_HOUSEHOLDS = nomis_table(
    CENSUS_DEPRIVATION,
    "Households in each local authority deprived in three or more dimensions.",
)
_OVERCROWDED_PEOPLE = nomis_table(
    CENSUS_OCCUPANCY, "People in overcrowded households in each local authority."
)
_BY_ETHNIC_GROUP = nomis_table(
    CENSUS_ETHNIC_GROUP, "Residents of each local authority, by ethnic group."
)
_BY_DISABILITY = nomis_table(
    CENSUS_DISABILITY, "Residents of each local authority, by disability."
)
# The Welsh index is kept with its residents, so both are kept by one download.
_WALES_INDEX = partial(download_imd, 2025, "Wales")

DATASETS = (
    Dataset(
        IOD_2025,
        "people",
        _NEIGHBOURHOODS,
        ("E",),
        _NEIGHBOURHOOD_REACH,
        downloads=(partial(download_imd, 2025, "England"),),
    ),
    Dataset(
        WIMD_2025,
        "people",
        _NEIGHBOURHOODS,
        ("W",),
        _NEIGHBOURHOOD_REACH,
        downloads=(_WALES_INDEX,),
    ),
    Dataset(
        WALES_RESIDENTS,
        "people",
        _NEIGHBOURHOODS,
        ("W",),
        _NEIGHBOURHOOD_REACH,
        downloads=(_WALES_INDEX,),
    ),
    Dataset(
        DFT_CONNECTIVITY_2025,
        "transport",
        _NEIGHBOURHOODS,
        ENGLAND_AND_WALES,
        ("reach-connectivity",),
        downloads=(download_connectivity,),
    ),
    Dataset(
        ONS_RURAL_URBAN_2021,
        "land-and-property",
        _NEIGHBOURHOODS,
        ENGLAND_AND_WALES,
        ("reach-rural-urban",),
        downloads=(download_rural_urban,),
    ),
    Dataset(
        _UNEMPLOYMENT,
        "business-and-economy",
        _LOCAL_AUTHORITIES,
        ENGLAND_AND_WALES,
        _NEED,
        downloads=_kept_for_analyses(_UNEMPLOYMENT),
    ),
    Dataset(
        _BY_SEX,
        "people",
        _LOCAL_AUTHORITIES,
        ENGLAND_AND_WALES,
        (*_NEED, "who-we-miss"),
        downloads=_kept_for_analyses(_BY_SEX),
    ),
    Dataset(
        _DEPRIVED_HOUSEHOLDS,
        "people",
        _LOCAL_AUTHORITIES,
        ENGLAND_AND_WALES,
        _NEED,
        downloads=_kept_for_analyses(_DEPRIVED_HOUSEHOLDS),
    ),
    Dataset(
        _OVERCROWDED_PEOPLE,
        "people",
        _LOCAL_AUTHORITIES,
        ENGLAND_AND_WALES,
        _NEED,
        downloads=_kept_for_analyses(_OVERCROWDED_PEOPLE),
    ),
    Dataset(
        MHCLG_HOMELESSNESS,
        "people",
        _TODAYS_COUNCILS,
        ("E",),
        _NEED,
        downloads=_kept_for_analyses(MHCLG_HOMELESSNESS),
    ),
    Dataset(
        WELSH_GOVERNMENT_HOMELESSNESS,
        "people",
        _TODAYS_COUNCILS,
        ("W",),
        _NEED,
        downloads=_kept_for_analyses(WELSH_GOVERNMENT_HOMELESSNESS),
    ),
    Dataset(
        DESNZ_FUEL_POVERTY,
        "people",
        _TODAYS_COUNCILS,
        ("E",),
        _NEED,
        downloads=_kept_for_analyses(DESNZ_FUEL_POVERTY),
    ),
    # The loader reads every nation. The analyses compare England and Wales.
    Dataset(
        DWP_CHILDREN_LOW_INCOME,
        "people",
        _LOCAL_AUTHORITIES,
        _EVERY_NATION,
        _NEED,
        downloads=_kept_for_analyses(DWP_CHILDREN_LOW_INCOME),
    ),
    # The loader reads every nation. The analyses compare England and Wales.
    Dataset(
        HOME_OFFICE_ASYLUM_SUPPORT,
        "people",
        _TODAYS_COUNCILS,
        _EVERY_NATION,
        _NEED,
        downloads=_kept_for_analyses(HOME_OFFICE_ASYLUM_SUPPORT),
    ),
    # Published for upper-tier councils, as they were in 2023. The needs share
    # the figures out to councils.
    Dataset(
        UKHSA_CHILDHOOD_VACCINATIONS,
        "people",
        "Counties and unitary authorities (2023)",
        ("E",),
        _NEED,
        downloads=_kept_for_analyses(UKHSA_CHILDHOOD_VACCINATIONS),
    ),
    # Published for community safety partnerships. The needs share the
    # figures out to councils.
    Dataset(
        ONS_POLICE_RECORDED_CRIME,
        "people",
        "Community safety partnerships (2025)",
        ENGLAND_AND_WALES,
        _NEED,
        downloads=_kept_for_analyses(ONS_POLICE_RECORDED_CRIME),
    ),
    Dataset(
        _BY_ETHNIC_GROUP,
        "people",
        _LOCAL_AUTHORITIES,
        ENGLAND_AND_WALES,
        ("who-we-miss",),
        downloads=_kept_for_analyses(_BY_ETHNIC_GROUP),
    ),
    Dataset(
        _BY_DISABILITY,
        "people",
        _LOCAL_AUTHORITIES,
        ENGLAND_AND_WALES,
        ("who-we-miss",),
        downloads=_kept_for_analyses(_BY_DISABILITY),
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
        ENGLAND_AND_WALES,
        _EVERY_ANALYSIS,
        downloads=(_keep_postcode_table,),
    ),
    Dataset(
        LOCAL_AUTHORITY_CENTRES,
        "environment",
        _TODAYS_COUNCILS,
        ENGLAND_AND_WALES,
        ("access-distance",),
        downloads=_kept_for_analyses(LOCAL_AUTHORITY_CENTRES),
    ),
    Dataset(
        NEIGHBOURHOOD_CENTRES,
        "environment",
        _NEIGHBOURHOODS,
        ENGLAND_AND_WALES,
        ("access-distance",),
        downloads=_kept_for_analyses(NEIGHBOURHOOD_CENTRES),
    ),
    Dataset(
        UK_COMPOSITE_IMD,
        "people",
        "Neighbourhoods, data zones and super output areas",
        _EVERY_NATION,
    ),
    Dataset(
        IOD_2019,
        "people",
        "Lower layer Super Output Areas (2011)",
        ("E",),
        downloads=(partial(download_imd, 2019, "England"),),
    ),
    Dataset(
        WIMD_2019,
        "people",
        "Lower layer Super Output Areas (2011)",
        ("W",),
    ),
    Dataset(SIMD_2020, "people", "Data zones (2011)", ("S",)),
    Dataset(NIMDM_2017, "people", "Super output areas (2001)", ("N",)),
    # Comes with the package, so there is nothing to fetch.
    Dataset(
        ONS_CODE_HISTORY,
        "government-and-parliament",
        "Local authorities, by every year's codes",
        _EVERY_NATION,
        (*_NEED, "who-we-miss"),
    ),
    # Comes with the package, so there is nothing to fetch.
    Dataset(
        ONS_LOCAL_AUTHORITY_LOOKUPS,
        "government-and-parliament",
        f"{_TODAYS_COUNCILS}, with their counties, community safety "
        "partnerships, police force areas, combined authorities and regions",
        ENGLAND_AND_WALES,
        _EVERY_ANALYSIS,
    ),
    # Comes with the package, so there is nothing to fetch.
    Dataset(
        LIEUTENANCIES_ACT,
        "government-and-parliament",
        f"{_TODAYS_COUNCILS}, by ceremonial county",
        ("E",),
        _EVERY_ANALYSIS,
    ),
    # A live service, so there is nothing to keep.
    Dataset(
        DFE_EDUCATION_STATISTICS,
        "people",
        "Local authorities (upper tier), and others",
        ("E",),
    ),
)
