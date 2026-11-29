"""
KindTech IMD API

Loads UK deprivation data, keyed on ONS geography codes so it joins to
:func:`uk_open_data.geo.load_geodata` and :func:`uk_open_data.ons.load_ons`.

A single nation returns its **official** index; ``"UK"`` returns a composite
for cross-nation comparison:

- ``nation="England"`` — the official **English Indices of Deprivation**
  (gov.uk File 7). ``year=2025`` (default, 2021 LSOAs) or ``year=2019`` (2011
  LSOAs); both carry all seven domains, ranks, deciles and a population
  denominator. Within-England rankings.
- ``nation="Wales"``/``"Scotland"``/``"Northern Ireland"`` — the official
  within-nation index (WIMD 2019 / SIMD 2020 / NIMDM 2017), fetched from each
  government source (gov.wales ODS, gov.scot XLSX, Open Data NI CSV).
- ``nation="UK"`` (default) — the **composite UK IMD** by
  `mySociety <https://github.com/mysociety/composite_uk_imd>`_, which re-ranks
  all four nations' indices onto one UK-wide scale. This is the *only* way to
  compare deprivation across nations; its rank/decile are UK-wide, not a
  nation's official figures.

    >>> from uk_open_data import load_imd
    >>> uk = load_imd()                              # composite, cross-nation
    >>> england = load_imd(nation="England")         # official IoD 2025
    >>> england_19 = load_imd(nation="England", year=2019)  # official IoD 2019
"""

import csv
import logging
from collections.abc import Mapping
from datetime import date
from io import StringIO
from pathlib import Path
from typing import Any

import narwhals.stable.v2 as nw
import requests

from uk_open_data._frames import (
    csv_to_frame,
    dicts_to_frame,
    get_native_namespace,
    read_spreadsheet_rows,
)
from uk_open_data._kept import kept_file, read_kept, write_kept

# England-anchored composite (all four nations on one UK scale), 2017-2020.
COMPOSITE_IMD_URL = (
    "https://raw.githubusercontent.com/mysociety/composite_uk_imd/"
    "main/data/uk_index/UK_IMD_E.csv"
)

# English Indices of Deprivation, File 7 (all ranks/scores/deciles + population).
ENGLAND_IMD_2025_URL = (
    "https://assets.publishing.service.gov.uk/media/691ded56d140bbbaa59a2a7d/"
    "File_7_IoD2025_All_Ranks_Scores_Deciles_Population_Denominators.csv"
)
ENGLAND_IMD_2019_URL = (
    "https://assets.publishing.service.gov.uk/government/uploads/system/uploads/"
    "attachment_data/file/845345/"
    "File_7_-_All_IoD2019_Scores__Ranks__Deciles_and_Population_Denominators_3.csv"
)

# Official Welsh / Scottish / NI indices (each on its own geography and domains).
WALES_WIMD_2019_URL = (
    "https://www.gov.wales/sites/default/files/statistics-and-research/2022-02/"
    "welsh-index-multiple-deprivation-2019-index-and-domain-ranks-by-small-area.ods"
)
SCOTLAND_SIMD_2020_URL = (
    "https://www.gov.scot/binaries/content/documents/govscot/publications/"
    "statistics/2020/01/"
    "scottish-index-of-multiple-deprivation-2020-ranks-and-domain-ranks/documents/"
    "scottish-index-of-multiple-deprivation-2020-ranks-and-domain-ranks/"
    "scottish-index-of-multiple-deprivation-2020-ranks-and-domain-ranks/"
    "govscot%3Adocument/SIMD%2B2020v2%2B-%2Branks.xlsx"
)
NI_NIMDM_2017_URL = (
    "https://admin.opendatani.gov.uk/dataset/"
    "e202fde9-7f0b-4d88-8711-e18a8817cff8/resource/"
    "60f31f62-53e7-424c-8fb5-d3b1c66ea277/download/nimdm2017-soa.csv"
)

# Composite columns -> KindTech names. Used ONLY for UK-wide, cross-nation
# comparison: every area is re-ranked onto a single UK scale, so ``imd_rank`` /
# ``imd_decile`` here are UK-wide, not a nation's official figures.
_COMPOSITE_COLUMNS = {
    "lsoa": "geography_code",
    "nation": "nation",
    "UK_IMD_E_score": "imd_score",
    "UK_IMD_E_rank": "imd_rank",
    "UK_IMD_E_pop_decile": "imd_decile",
    "UK_IMD_E_pop_quintile": "imd_quintile",
    "original_decile": "nation_decile",
    "income_score": "income_score",
    "employment_score": "employment_score",
    "overall_local_score": "local_score",
}

# Official within-nation indices for Wales / Scotland / NI. Each publishes ranks
# (1 = most deprived) over its own geography and its own domain set; we derive a
# within-nation decile from the overall rank. ``read`` returns raw source rows.
_NATIONAL_SOURCES: dict[str, dict[str, Any]] = {
    "W": {
        "format": "ods",
        "url": WALES_WIMD_2019_URL,
        "sheet": "WIMD_2019_ranks",
        "header_row": 2,
        "code": "LSOA code",
        "name": "LSOA name (Eng)",
        "rank": "WIMD 2019",
        "population": None,
        "domains": {
            "income": "Income",
            "employment": "Employment",
            "health": "Health",
            "education": "Education",
            "access": "Access to Services",
            "housing": "Housing",
            "community_safety": "Community Safety",
            "physical_environment": "Physical Environment",
        },
    },
    "S": {
        "format": "xlsx",
        "url": SCOTLAND_SIMD_2020_URL,
        "sheet": "SIMD 2020v2 ranks",
        "header_row": 0,
        "code": "Data_Zone",
        "name": None,
        "rank": "SIMD2020v2_Rank",
        "population": "Total_population",
        "domains": {
            "income": "SIMD2020v2_Income_Domain_Rank",
            "employment": "SIMD2020_Employment_Domain_Rank",
            "health": "SIMD2020_Health_Domain_Rank",
            "education": "SIMD2020_Education_Domain_Rank",
            "access": "SIMD2020_Access_Domain_Rank",
            "crime": "SIMD2020_Crime_Domain_Rank",
            "housing": "SIMD2020_Housing_Domain_Rank",
        },
    },
    "N": {
        "format": "csv",
        "url": NI_NIMDM_2017_URL,
        "code": "SOA2001",
        "name": "SOA2001name",
        "rank": "MDM_rank",
        "population": None,
        "domains": {
            "income": "D1_Income_rank",
            "employment": "D2_Empl_rank",
            "health": "D3_Health_rank",
            "education": "P4_Education_rank",
            "access": "P5_Access_rank",
            "living_environment": "D6_LivEnv_rank",
            "crime_disorder": "D7_CD_rank",
        },
    },
}

# IoD2025 File 7 domains: this package's prefix -> (Score column, domain label).
# Each domain also has "<label> Rank (where 1 is most deprived)" and
# "<label> Decile (where 1 is most deprived 10% of LSOAs)" columns.
_ENGLAND_2025_DOMAINS = {
    "income": ("Income Score (rate)", "Income"),
    "employment": ("Employment Score (rate)", "Employment"),
    "education": (
        "Education, Skills and Training Score",
        "Education, Skills and Training",
    ),
    "health": (
        "Health Deprivation and Disability Score",
        "Health Deprivation and Disability",
    ),
    "crime": ("Crime Score", "Crime"),
    "housing": (
        "Barriers to Housing and Services Score",
        "Barriers to Housing and Services",
    ),
    "living_environment": ("Living Environment Score", "Living Environment"),
}

_RANK_SUFFIX = "Rank (where 1 is most deprived)"
_DECILE_SUFFIX = "Decile (where 1 is most deprived 10% of LSOAs)"
_IMD = "Index of Multiple Deprivation (IMD)"


def _england_columns(
    lsoa_year: int, lad_year: int, population_col: str
) -> dict[str, str]:
    """England IoD File 7 column names -> KindTech names (overall IMD + domains).

    The 2019 and 2025 files share the same domain columns; only the LSOA
    vintage, the LAD year and the population-denominator column name differ.
    """
    columns = {
        f"LSOA code ({lsoa_year})": "geography_code",
        f"LSOA name ({lsoa_year})": "geography_name",
        f"Local Authority District code ({lad_year})": "lad_code",
        f"Local Authority District name ({lad_year})": "lad_name",
        f"{_IMD} Score": "imd_score",
        f"{_IMD} {_RANK_SUFFIX}": "imd_rank",
        f"{_IMD} {_DECILE_SUFFIX}": "imd_decile",
    }
    for prefix, (score_col, label) in _ENGLAND_2025_DOMAINS.items():
        columns[score_col] = f"{prefix}_score"
        columns[f"{label} {_RANK_SUFFIX}"] = f"{prefix}_rank"
        columns[f"{label} {_DECILE_SUFFIX}"] = f"{prefix}_decile"
    # Population denominator (same LSOA vintage) — handy for per-capita work.
    columns[population_col] = "population"
    return columns


# 2025: 2021 LSOAs, 2024 LADs, mid-2022 population.
_ENGLAND_2025_COLUMNS = _england_columns(2021, 2024, "Total population: mid 2022")
# 2019: 2011 LSOAs, 2019 LADs, mid-2015 population.
_ENGLAND_2019_COLUMNS = _england_columns(
    2011, 2019, "Total population: mid 2015 (excluding prisoners)"
)

# Friendly nation names / codes -> the composite's single-letter codes.
_NATION_CODES = {
    "E": "E",
    "ENGLAND": "E",
    "W": "W",
    "WALES": "W",
    "S": "S",
    "SCOTLAND": "S",
    "N": "N",
    "NI": "N",
    "NORTHERN IRELAND": "N",
}
_NATION_NAMES = {"E": "England", "W": "Wales", "S": "Scotland", "N": "Northern Ireland"}

# A copy of the English index kept on this machine (see keep_imd).
IMD_FOLDER = "imd"
IMD_FILE_FORMAT = "kindtech-imd-1"
# What a kept copy must hold. Other columns are empty when it leaves them out.
KEPT_IMD_REQUIRED = (
    "geography_code",
    "geography_name",
    "lad_code",
    "lad_name",
    "imd_decile",
    "population",
)

logger = logging.getLogger(__name__)

# In-process caches keyed by URL — these are static releases, so one fetch per
# source per session is enough. ``_CACHE`` holds parsed CSV frames; ``_ROWS``
# holds each nation's rows once they are known to be its index.
_CACHE: dict[str, nw.DataFrame] = {}
_ROWS: dict[str, list[dict[str, Any]]] = {}
# The note of each kept copy that has been read, under the same key as its
# frame in ``_CACHE``, so the note does not cost a second read of the file.
_NOTES: dict[str, str] = {}


def _resolve_nation(nation: str | None) -> str | None:
    """Validate a nation argument; return its code, or None for UK-wide."""
    if nation is None or nation.upper() in {"UK", "ALL"}:
        return None
    key = nation.strip().upper()
    if key not in _NATION_CODES:
        valid = "UK, England, Wales, Scotland, Northern Ireland"
        msg = f"Unknown nation {nation!r}. Use one of: {valid}."
        raise ValueError(msg)
    return _NATION_CODES[key]


def _fetch(url: str) -> requests.Response:
    """Fetch a published file, raising when the source answers with an error."""
    logger.info("Fetching IMD data: %s", url)
    response = requests.get(url, timeout=60)
    response.raise_for_status()
    return response


def _fetch_raw(url: str) -> nw.DataFrame:
    """Fetch and parse a CSV into a narwhals DataFrame (cached by URL)."""
    if url not in _CACHE:
        frame = csv_to_frame(_fetch(url).text)
        _CACHE[url] = nw.from_native(frame, eager_only=True)
    return _CACHE[url]


def _renamed(url: str, columns: dict[str, str]) -> nw.DataFrame:
    """Fetch a source and rename/select to KindTech columns."""
    frame = _fetch_raw(url)
    return frame.rename(columns).select(list(columns.values()))


def _load_composite_uk(url: str) -> Any:
    """UK-wide composite: every area on one cross-nation ranking."""
    return _renamed(url, _COMPOSITE_COLUMNS).to_native()


def _load_england(default_url: str, columns: dict[str, str], url: str | None) -> Any:
    """Official England IoD (File 7), 2019 or 2025 depending on ``columns``."""
    frame = _renamed(url or default_url, columns)
    return frame.with_columns(nation=nw.lit("E")).to_native()


def _national_source_rows(nation_code: str) -> list[dict[str, Any]]:
    """Fetch and parse the raw rows of a nation's official index (cached).

    The rows are kept only once they are known to be the index, so a page
    served in its place is not kept for the rest of the session.

    Raises:
        ValueError: If the file has no rows, or no code or rank column.
    """
    if nation_code not in _ROWS:
        cfg = _NATIONAL_SOURCES[nation_code]
        response = _fetch(cfg["url"])
        if cfg["format"] == "csv":
            rows = list(csv.DictReader(StringIO(response.text)))
        else:
            rows = read_spreadsheet_rows(
                response.content, cfg["sheet"], cfg["header_row"]
            )
        if not rows or any(cfg[column] not in rows[0] for column in ("code", "rank")):
            name = _NATION_NAMES[nation_code]
            msg = (
                f"The file published for {name}'s index has no rows of the "
                "index. It may have moved or changed."
            )
            raise ValueError(msg)
        _ROWS[nation_code] = rows
    return _ROWS[nation_code]


def _decile_from_rank(rank: int, n_areas: int) -> int:
    """Within-nation decile from a rank (1 = most deprived 10%)."""
    return min(10, (rank - 1) * 10 // n_areas + 1)


def _load_national(nation_code: str) -> Any:
    """Official within-nation index for Wales/Scotland/NI.

    Each nation publishes ranks (1 = most deprived) over its own geography and
    domain set; ``imd_decile`` is derived within-nation from the overall rank.
    """
    cfg = _NATIONAL_SOURCES[nation_code]
    source_rows = _national_source_rows(nation_code)
    n_areas = len(source_rows)
    out: list[dict[str, Any]] = []
    for row in source_rows:
        rank = int(row[cfg["rank"]])
        record: dict[str, Any] = {
            "geography_code": row[cfg["code"]],
            "geography_name": row[cfg["name"]] if cfg["name"] else None,
            "nation": nation_code,
            "imd_rank": rank,
            "imd_decile": _decile_from_rank(rank, n_areas),
        }
        for prefix, source_col in cfg["domains"].items():
            record[f"{prefix}_rank"] = int(row[source_col])
        if cfg["population"]:
            record["population"] = int(row[cfg["population"]])
        out.append(record)
    return dicts_to_frame(out)


def _raise_no_2025(nation_code: str) -> None:
    """Explain why a nation has no 2025 index."""
    if nation_code == "W":
        msg = (
            "WIMD 2025 (Wales) is published on StatsWales without a stable "
            "machine-readable download endpoint, so it is not yet wired up. "
            "Use year=2019 for Wales for now."
        )
        raise ValueError(msg)
    name = _NATION_NAMES[nation_code]
    latest = "SIMD 2020" if nation_code == "S" else "NIMDM 2017"
    msg = (
        f"No 2025 deprivation index exists for {name}; the latest is {latest}. "
        "Use year=2019 to access it."
    )
    raise ValueError(msg)


def load_imd(
    nation: str | None = "UK",
    year: int | None = None,
    url: str | None = None,
) -> Any:
    """Load UK deprivation data.

    Single nations return their **official** index; ``"UK"`` returns the
    mySociety composite, which re-ranks all four nations onto one scale and is
    the only way to compare deprivation *across* nations.

    Args:
        nation: ``"UK"`` (default — composite, cross-nation), or a nation:
            ``"England"``, ``"Wales"``, ``"Scotland"``,
            ``"Northern Ireland"`` (codes ``E``/``W``/``S``/``N`` also work).
        year: For ``"England"``, ``2025`` (default — official IoD 2025, 2021
            LSOAs) or ``2019`` (official IoD 2019, 2011 LSOAs). For
            ``"UK"``/Wales/Scotland/NI only ``2019`` is available (the composite
            era); it defaults there. Wales 2025 is pending; Scotland/NI have no
            2025 release.
        url: Override the source URL (mainly for testing).

    A copy of the English index kept on this machine with :func:`keep_imd` or
    :func:`download_imd` is read in place of the download, unless ``url`` is
    given.

    Returns:
        DataFrame (pandas or polars), one row per area, keyed on
        ``geography_code``.

        - ``nation="UK"``: ``geography_code``, ``nation``, ``imd_rank``,
          ``imd_decile``, ``imd_quintile`` (all **UK-wide**), ``nation_decile``
          (the official within-nation decile), and income/employment/local
          scores.
        - ``nation="England"``: ``geography_code`` (2021 LSOA for 2025, 2011 for
          2019), ``geography_name``, ``nation``, ``lad_code``, ``lad_name``,
          ``imd_score``/``imd_rank``/``imd_decile``, plus score+rank+decile for
          the seven domains (income, employment, education, health, crime,
          housing, living_environment) and a ``population`` denominator.
          Official within-England figures (rank 1 = most deprived).
        - ``nation="Wales"``/``"Scotland"``/``"Northern Ireland"``:
          ``geography_code`` (LSOA / Data Zone / SOA), ``geography_name``,
          ``nation``, ``imd_rank`` and a within-nation ``imd_decile`` derived
          from it, plus a ``<domain>_rank`` per domain (domain sets differ by
          nation). Scotland also returns ``population``.

    Raises:
        ValueError: If ``nation`` is unrecognised, ``year``/``nation`` name a
            combination with no published index, or a published file is not
            the index.
        requests.RequestException: If a published file cannot be fetched.
        ImportError: If neither pandas nor polars is installed.
    """
    nation_code = _resolve_nation(nation)

    # UK-wide: the composite is the only cross-nation index.
    if nation_code is None:
        if year not in (None, 2019):
            msg = (
                "UK-wide deprivation is only available as the composite "
                "(year=2019). For the latest official index choose a nation, "
                "e.g. load_imd(nation='England')."
            )
            raise ValueError(msg)
        return _load_composite_uk(url or COMPOSITE_IMD_URL)

    # England: official IoD, 2019 (2011 LSOAs) or 2025 (2021 LSOAs).
    if nation_code == "E":
        year = 2025 if year is None else year
        kept = _read_kept_england(year) if url is None else None
        if kept is not None:
            return kept
        if year == 2025:
            return _load_england(ENGLAND_IMD_2025_URL, _ENGLAND_2025_COLUMNS, url)
        if year == 2019:
            return _load_england(ENGLAND_IMD_2019_URL, _ENGLAND_2019_COLUMNS, url)
        msg = "England IoD is available for year=2019 or year=2025."
        raise ValueError(msg)

    # Wales / Scotland / NI: official within-nation index (2019 era).
    year = 2019 if year is None else year
    if year == 2025:
        _raise_no_2025(nation_code)
    if year != 2019:
        name = _NATION_NAMES[nation_code]
        msg = f"{name}'s official index is only available for year=2019."
        raise ValueError(msg)
    return _load_national(nation_code)


# --- a copy of the English index kept on this machine ----------------------


def imd_path(year: int = 2025) -> Path | None:
    """Return where the English index is kept on this machine, or None.

    Args:
        year: ``2025`` or ``2019``.
    """
    path = kept_file(IMD_FOLDER, f"england-{year}")
    return path if path.is_file() else None


def kept_imd_note(year: int = 2025) -> str | None:
    """Return the note a kept copy of the English index was kept with, or None.

    Raises:
        ValueError: If the kept file cannot be read.
    """
    path = imd_path(year)
    if path is None:
        return None
    key = _kept_key(path)
    if key not in _NOTES:
        kept = read_kept(IMD_FOLDER, f"england-{year}", IMD_FILE_FORMAT)
        if kept is None:
            return None
        _NOTES[key] = kept["note"]
    return _NOTES[key]


def keep_imd(table: Any, note: str, year: int = 2025) -> Path:
    """Keep the English index on this machine, so it is not downloaded.

    :func:`load_imd` then reads the copy for ``nation="England"`` and that
    year, so a server or a demonstration works without the network. The copy
    lives in the data folder (see
    :func:`uk_open_data.postcodes.offline.data_dir`).

    Args:
        table: A pandas or polars DataFrame, or a list of row dictionaries,
            with one row per neighbourhood and the columns :func:`load_imd`
            returns for England. It must have ``geography_code``,
            ``geography_name``, ``lad_code``, ``lad_name``, ``imd_decile`` and
            ``population``. Any other column it leaves out is kept as empty.
        note: Where the figures came from, in a few words. An analysis shows it
            with the source in every result that uses the copy.
        year: The release the table stands for, ``2025`` or ``2019``.

    Returns:
        The path of the file written.

    Raises:
        ValueError: If the year is not a release, or a needed column is
            missing.
    """
    columns = _england_columns_for(year)
    held = _as_columns(table)
    missing = [name for name in KEPT_IMD_REQUIRED if name not in held]
    if missing:
        msg = f"The table to keep needs these columns too: {', '.join(missing)}."
        raise ValueError(msg)
    size = len(held["geography_code"])
    content = {
        "nation": "England",
        "year": year,
        "columns": {
            name: held[name] if name in held else [None] * size for name in columns
        },
    }
    return write_kept(
        IMD_FOLDER, f"england-{year}", IMD_FILE_FORMAT, note, content, compact=True
    )


def download_imd(year: int = 2025) -> Path:
    """Fetch the English index from gov.uk and keep it on this machine.

    Run this once when a server is built. Only the published file is fetched.

    Args:
        year: ``2025`` or ``2019``.

    Returns:
        The path of the file written.

    Raises:
        ValueError: If the year is not a release.
    """
    _england_columns_for(year)
    url = ENGLAND_IMD_2025_URL if year == 2025 else ENGLAND_IMD_2019_URL
    source = _ENGLAND_2025_COLUMNS if year == 2025 else _ENGLAND_2019_COLUMNS
    fetched = _load_england(url, source, None)
    note = f"fetched from gov.uk on {date.today().isoformat()}."
    return keep_imd(fetched, note, year)


def _england_columns_for(year: int) -> list[str]:
    """Return the columns load_imd gives for England in a year."""
    if year == 2025:
        return [*_ENGLAND_2025_COLUMNS.values(), "nation"]
    if year == 2019:
        return [*_ENGLAND_2019_COLUMNS.values(), "nation"]
    msg = "England IoD is available for year=2019 or year=2025."
    raise ValueError(msg)


def _as_columns(table: Any) -> dict[str, list[Any]]:
    """Turn a DataFrame or a list of rows into plain lists, one per column."""
    if isinstance(table, list):
        names = list(table[0]) if table else []
        if not all(isinstance(row, Mapping) for row in table):
            msg = "A table given as a list must be a list of row dictionaries."
            raise ValueError(msg)
        held = {name: [row.get(name) for row in table] for name in names}
    else:
        frame = nw.from_native(table, eager_only=True)
        held = {name: frame[name].to_list() for name in frame.columns}
    return {
        name: [_json_value(value) for value in values] for name, values in held.items()
    }


def _json_value(value: Any) -> Any:
    """Return a cell as a value JSON can hold, with None for a missing number."""
    if value is None or isinstance(value, str | bool | int):
        return value
    if value != value:  # NaN
        return None
    return float(value)


def _kept_key(path: Path) -> str:
    """Name a kept file as it is now, so a changed file is read again."""
    return f"kept:{path}:{path.stat().st_mtime_ns}"


def _read_kept_england(year: int) -> Any:
    """Read the kept copy of the English index as a DataFrame, or None.

    Raises:
        ValueError: If the kept file cannot be read.
    """
    path = imd_path(year)
    if path is None:
        return None
    key = _kept_key(path)
    if key not in _CACHE:
        kept = read_kept(IMD_FOLDER, f"england-{year}", IMD_FILE_FORMAT) or {}
        columns = kept.get("columns")
        wanted = _england_columns_for(year)
        if not isinstance(columns, dict) or any(name not in columns for name in wanted):
            msg = (
                f"{path.name} does not hold the English index. Fetch it again "
                "with uk_open_data.imd.download_imd()."
            )
            raise ValueError(msg)
        _NOTES[key] = kept["note"]
        columns["nation"] = ["E"] * len(columns["geography_code"])
        native = get_native_namespace().DataFrame({n: columns[n] for n in wanted})
        _CACHE[key] = nw.from_native(native, eager_only=True)
    # A copy, so a caller that changes its table does not change the next one.
    return _CACHE[key].clone().to_native()
