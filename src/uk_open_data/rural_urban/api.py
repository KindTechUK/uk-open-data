"""
Rural Urban Classification

Loads the Office for National Statistics' Rural Urban Classification (2021) of
every neighbourhood (2021 Lower layer Super Output Area) in England and Wales.
Each neighbourhood is in one of six classes: urban, larger rural or smaller
rural, each nearer to or further from a major town or city.

    >>> from uk_open_data.rural_urban import load_rural_urban
    >>> classes = load_rural_urban()
    >>> classes[["geography_code", "ruc_code", "urban_rural"]]

ONS gives the table a thousand rows at a time, so :func:`download_rural_urban`
keeps it on this machine once, and :func:`load_rural_urban` reads that copy from
then on.

Published by the Office for National Statistics under the Open Government
Licence v3.0:
https://geoportal.statistics.gov.uk/datasets/9dbf7613cbb147b8bb8627ddb3568cff
"""

from datetime import date
from pathlib import Path
from typing import Any

import narwhals.stable.v2 as nw

from uk_open_data import _caches
from uk_open_data._frames import dicts_to_frame, get_native_namespace
from uk_open_data._kept import kept_file, kept_key, read_kept, table_columns, write_kept
from uk_open_data.geo._catalog import get_service_url
from uk_open_data.geo.api import _query_arcgis_service

RURAL_URBAN_SERVICE = get_service_url("LSOA21_RUC21_EW_LU")
RURAL_URBAN_PAGE = (
    "https://geoportal.statistics.gov.uk/datasets/9dbf7613cbb147b8bb8627ddb3568cff"
)
# The six classes, in ONS's order, by ONS's code: the
# name ONS gives each, and whether it is urban or rural.
CLASSES = {
    "UN1": ("Urban: Nearer to a major town or city", "Urban"),
    "UF1": ("Urban: Further from a major town or city", "Urban"),
    "RLN1": ("Larger rural: Nearer to a major town or city", "Rural"),
    "RLF1": ("Larger rural: Further from a major town or city", "Rural"),
    "RSN1": ("Smaller rural: Nearer to a major town or city", "Rural"),
    "RSF1": ("Smaller rural: Further from a major town or city", "Rural"),
}
# The columns the loader returns, and the table's field each comes from.
FIELDS = {
    "geography_code": "LSOA21CD",
    "geography_name": "LSOA21NM",
    "ruc_code": "RUC21CD",
    "ruc_name": "RUC21NM",
    "urban_rural": "Urban_rural_flag",
}
COLUMNS = tuple(FIELDS)
RURAL_URBAN_FOLDER = "rural-urban"
RURAL_URBAN_FILE_FORMAT = "kindtech-rural-urban-1"
KEPT_NAME = "rural-urban-2021"
# The classes read in this session, by where they came from. It holds one
# table: reading from somewhere new replaces it.
_CACHE: dict[str, nw.DataFrame] = {}
# The note each kept copy read in this session was kept with, by its key.
_NOTES: dict[str, str] = {}


@_caches.register
def _clear_cache() -> None:
    """Forget the classes read in this process, so they are read again."""
    _CACHE.clear()
    _NOTES.clear()


def load_rural_urban() -> Any:
    """Load the rural-urban class of every neighbourhood in England and Wales.

    Reads the copy kept by :func:`download_rural_urban` when there is one, and
    otherwise fetches the table from the ONS Open Geography Portal. Either way
    the classes are held in memory for the rest of the session.

    Returns:
        A pandas or polars DataFrame, whichever is installed, with one row per
        2021 neighbourhood: ``geography_code``, ``geography_name``,
        ``ruc_code`` (one of ``UN1``, ``UF1``, ``RLN1``, ``RLF1``, ``RSN1`` and
        ``RSF1``), ``ruc_name``, the class as ONS names it, such as "Larger
        rural: Further from a major town or city", and ``urban_rural``,
        "Urban" or "Rural".

    Raises:
        ValueError: If the table is empty, holds a class this does not know
            or lists a neighbourhood twice, or the kept copy cannot be read.
        requests.RequestException: If the table cannot be fetched.
    """
    path = rural_urban_path()
    key = RURAL_URBAN_SERVICE if path is None else kept_key(path)
    if key not in _CACHE:
        native = _fetch() if path is None else _read_kept(key)
        _CACHE.clear()
        _CACHE[key] = nw.from_native(native, eager_only=True)
    # A copy, so a caller that changes its table does not change the next one.
    return _CACHE[key].clone().to_native()


def rural_urban_path() -> Path | None:
    """Return where the classes are kept on this machine, or None when they are not."""
    path = kept_file(RURAL_URBAN_FOLDER, KEPT_NAME)
    return path if path.is_file() else None


def kept_rural_urban_note() -> str | None:
    """Return the note the kept copy of the classes was kept with, or None.

    The copy is read, as :func:`load_rural_urban` reads it, unless it was read
    already in this session.

    Raises:
        ValueError: If the kept copy cannot be read.
    """
    path = rural_urban_path()
    if path is None:
        return None
    key = kept_key(path)
    if key not in _NOTES:
        load_rural_urban()
    return _NOTES.get(key)


def download_rural_urban() -> Path:
    """Fetch the rural-urban classes and keep them on this machine.

    Run this once when a server is built. :func:`load_rural_urban` then reads
    the copy instead of asking the Open Geography Portal for every page. The
    copy lives in the data folder (see
    :func:`uk_open_data.postcodes.offline.data_dir`).

    Returns:
        The path of the file written.

    Raises:
        ValueError: If the table is empty, holds a class this does not know
            or lists a neighbourhood twice.
        requests.RequestException: If the table cannot be fetched.
    """
    content = {"columns": table_columns(_fetch())}
    note = f"fetched from the ONS Open Geography Portal on {date.today().isoformat()}."
    return write_kept(
        RURAL_URBAN_FOLDER,
        KEPT_NAME,
        RURAL_URBAN_FILE_FORMAT,
        note,
        content,
        compact=True,
    )


def _fetch() -> Any:
    """Fetch the table, page by page, and check each neighbourhood's class."""
    features = _query_arcgis_service(RURAL_URBAN_SERVICE).get("features") or []
    if not features:
        raise ValueError(_changed("it holds no neighbourhoods"))
    rows = [_row(feature.get("properties") or {}) for feature in features]
    if _repeated([row["geography_code"] for row in rows]):
        raise ValueError(_changed("a neighbourhood is listed twice"))
    return dicts_to_frame(rows)


def _row(properties: dict[str, Any]) -> dict[str, Any]:
    """One neighbourhood's row, from the table's fields.

    Raises:
        ValueError: If it has no code, or its class is not one of the six, as
            ONS names them.
    """
    row = {column: properties.get(field) for column, field in FIELDS.items()}
    problem = _problem(row)
    if problem is not None:
        raise ValueError(_changed(problem))
    return row


def _problem(row: dict[str, Any]) -> str | None:
    """What is wrong with a neighbourhood's row, or None when nothing is."""
    code = row["geography_code"]
    if not isinstance(code, str) or not code:
        return "a neighbourhood has no code"
    named = (row["ruc_name"], row["urban_rural"])
    # A kept copy changed by hand can hold a list here, which no dict can look up.
    ruc_code = row["ruc_code"]
    if not isinstance(ruc_code, str) or CLASSES.get(ruc_code) != named:
        found = ", ".join(repr(value) for value in (row["ruc_code"], *named))
        return f"it has a class this does not know: {found}"
    return None


def _repeated(codes: list[str]) -> bool:
    """Whether a neighbourhood is listed twice, which would give it two classes."""
    return len(set(codes)) != len(codes)


def _changed(what: str) -> str:
    """Say that ONS's table has changed, and what was found."""
    return (
        f"The ONS Rural Urban Classification could not be read: {what}. The "
        f"table at {RURAL_URBAN_SERVICE} may have moved or changed."
    )


def _read_kept(key: str) -> Any:
    """Read the kept copy of the classes as a DataFrame, and keep its note.

    Args:
        key: The copy's key, as :func:`kept_key` names it.

    Raises:
        ValueError: If the kept file does not hold the classes.
    """
    kept = read_kept(RURAL_URBAN_FOLDER, KEPT_NAME, RURAL_URBAN_FILE_FORMAT) or {}
    columns = _kept_columns(kept.get("columns"))
    if columns is None:
        msg = (
            f"{KEPT_NAME}.json does not hold the rural-urban classes. Fetch them "
            "again with uk_open_data.rural_urban.download_rural_urban()."
        )
        raise ValueError(msg)
    _NOTES[key] = str(kept.get("note") or "")
    return get_native_namespace().DataFrame(columns)


def _kept_columns(columns: Any) -> dict[str, list[Any]] | None:
    """The kept copy's columns, or None when they do not hold the classes.

    Each row is checked as a fetched one is, so a copy changed by hand, or
    kept by a version that read the table differently, is not used.
    """
    if not isinstance(columns, dict) or not all(
        isinstance(columns.get(column), list) for column in COLUMNS
    ):
        return None
    kept = {column: columns[column] for column in COLUMNS}
    if len({len(values) for values in kept.values()}) != 1 or not kept[COLUMNS[0]]:
        return None
    rows = zip(*kept.values(), strict=True)
    if any(_problem(dict(zip(COLUMNS, row, strict=True))) for row in rows):
        return None
    return None if _repeated(kept["geography_code"]) else kept
