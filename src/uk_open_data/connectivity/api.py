"""
Transport connectivity metric

Loads the Department for Transport's connectivity scores for every
neighbourhood (2021 Lower layer Super Output Area) in England and Wales. A
score says how easily people there can reach work, education, healthcare,
shops, leisure and other homes, from 0 (least) to 100 (most), by walking,
cycling, public transport and driving, and by all of these together.

    >>> from uk_open_data.connectivity import load_connectivity
    >>> scores = load_connectivity()
    >>> scores[["geography_code", "public_transport_overall"]]

The file is 68 MB, so :func:`download_connectivity` keeps the scores on this
machine once, and :func:`load_connectivity` reads that copy from then on.

Published by the Department for Transport under the Open Government Licence
v3.0: https://www.gov.uk/government/publications/transport-connectivity-metric
"""

import re
from datetime import date
from pathlib import Path
from typing import Any

import narwhals.stable.v2 as nw

from uk_open_data import _caches, _http
from uk_open_data._frames import (
    dicts_to_frame,
    get_native_namespace,
    read_spreadsheet_rows,
)
from uk_open_data._kept import kept_file, kept_key, read_kept, table_columns, write_kept

CONNECTIVITY_2025_URL = (
    "https://assets.publishing.service.gov.uk/media/68c966fc07d9e92bc5517b80/"
    "connectivity_metrics_2025.ods"
)
CONNECTIVITY_PAGE = (
    "https://www.gov.uk/government/publications/transport-connectivity-metric"
)
# The sheet of neighbourhood scores, under a title, with the code column first.
SHEET = "LSOA"
CODE = "LSOA21CD"
# DfT names each score "Purpose (mode)". A column name puts the mode first.
MODES = {
    "walking": "walking",
    "cycling": "cycling",
    "public transport": "public_transport",
    "driving": "driving",
    "overall": "all_modes",
}
# The last column, the score for every purpose by every mode, has no mode.
OVERALL = "Overall"
CONNECTIVITY_FOLDER = "connectivity"
CONNECTIVITY_FILE_FORMAT = "kindtech-connectivity-1"
KEPT_NAME = "connectivity-2025"
_SCORE = re.compile(r"(?P<purpose>.+?)\s*\((?P<mode>[^()]+)\)")
# The scores read in this session, by where they came from. It holds one
# table: reading from somewhere new replaces it.
_CACHE: dict[str, nw.DataFrame] = {}
# The note each kept copy read in this session was kept with, by its key.
_NOTES: dict[str, str] = {}


@_caches.register
def _clear_cache() -> None:
    """Forget the scores read in this process, so they are read again."""
    _CACHE.clear()
    _NOTES.clear()


def load_connectivity() -> Any:
    """Load the connectivity scores of every neighbourhood in England and Wales.

    Reads the copy kept by :func:`download_connectivity` when there is one, and
    otherwise fetches the file from gov.uk. Either way the scores are held in
    memory for the rest of the session.

    Returns:
        A pandas or polars DataFrame, whichever is installed, with one row per
        2021 neighbourhood: ``geography_code``, then one column per score,
        named by mode and purpose, such as ``walking_employment``,
        ``public_transport_healthcare`` or ``driving_overall``. Scores for
        every mode together start ``all_modes_``, and ``all_modes_overall`` is
        DfT's single overall score. DfT calls the public transport score for
        work "Business", so it is ``public_transport_business``.

    Raises:
        ValueError: If the file no longer has the sheet or the columns this
            reads, or the kept copy cannot be read.
        requests.RequestException: If the file cannot be fetched.
    """
    path = connectivity_path()
    key = CONNECTIVITY_2025_URL if path is None else kept_key(path)
    if key not in _CACHE:
        native = _fetch() if path is None else _read_kept(key)
        _CACHE.clear()
        _CACHE[key] = nw.from_native(native, eager_only=True)
    # A copy, so a caller that changes its table does not change the next one.
    return _CACHE[key].clone().to_native()


def connectivity_path() -> Path | None:
    """Return where the scores are kept on this machine, or None when they are not."""
    path = kept_file(CONNECTIVITY_FOLDER, KEPT_NAME)
    return path if path.is_file() else None


def kept_connectivity_note() -> str | None:
    """Return the note the kept copy of the scores was kept with, or None.

    The copy is read, as :func:`load_connectivity` reads it, unless it was
    read already in this session.

    Raises:
        ValueError: If the kept copy cannot be read.
    """
    path = connectivity_path()
    if path is None:
        return None
    key = kept_key(path)
    if key not in _NOTES:
        load_connectivity()
    return _NOTES.get(key)


def download_connectivity() -> Path:
    """Fetch the connectivity scores and keep them on this machine.

    Run this once when a server is built. :func:`load_connectivity` then reads
    the copy instead of fetching the 68 MB file. The copy lives in the data
    folder (see :func:`uk_open_data.postcodes.offline.data_dir`).

    Returns:
        The path of the file written.

    Raises:
        ValueError: If the file no longer has the sheet or the columns this
            reads.
        requests.RequestException: If the file cannot be fetched.
    """
    content = {"columns": table_columns(_fetch())}
    note = f"fetched from gov.uk on {date.today().isoformat()}."
    return write_kept(
        CONNECTIVITY_FOLDER,
        KEPT_NAME,
        CONNECTIVITY_FILE_FORMAT,
        note,
        content,
        compact=True,
    )


def _fetch() -> Any:
    """Fetch the file and read the neighbourhood scores out of it."""
    content = _http.get(CONNECTIVITY_2025_URL).content
    try:
        rows = read_spreadsheet_rows(content, SHEET, CODE)
    except ValueError as error:
        raise ValueError(_changed(f"it has no sheet '{SHEET}' of {CODE}")) from error
    if not rows:
        raise ValueError(_changed(f"the sheet '{SHEET}' has no neighbourhoods"))
    names = {header: _column(header) for header in rows[0] if header != CODE}
    return dicts_to_frame(
        [
            {
                "geography_code": str(row[CODE]),
                **{name: _score(row[header]) for header, name in names.items()},
            }
            for row in rows
        ]
    )


def _column(header: str) -> str:
    """Name a score's column by its mode and purpose: ``walking_employment``."""
    if header == OVERALL:
        return "all_modes_overall"
    match = _SCORE.fullmatch(header)
    mode = MODES.get(match["mode"].strip().lower()) if match else None
    if match is None or mode is None:
        raise ValueError(_changed(f"it has a column this does not know: {header!r}"))
    purpose = re.sub(r"\W+", "_", match["purpose"].replace("&", "and")).strip("_")
    return f"{mode}_{purpose.lower()}"


def _score(value: Any) -> float | None:
    """A score as a number, or None for an empty cell."""
    return None if value in (None, "") else float(value)


def _changed(what: str) -> str:
    """Say that DfT's file has changed, and what was found."""
    return (
        f"The Department for Transport connectivity metric could not be read: "
        f"{what}. The file at {CONNECTIVITY_2025_URL} may have moved or changed."
    )


def _read_kept(key: str) -> Any:
    """Read the kept copy of the scores as a DataFrame, and keep its note.

    Args:
        key: The copy's key, as :func:`kept_key` names it.

    Raises:
        ValueError: If the kept file does not hold the scores.
    """
    kept = read_kept(CONNECTIVITY_FOLDER, KEPT_NAME, CONNECTIVITY_FILE_FORMAT)
    columns = (kept or {}).get("columns")
    if not isinstance(columns, dict) or "geography_code" not in columns:
        msg = (
            f"{KEPT_NAME}.json does not hold the connectivity scores. Fetch them "
            "again with uk_open_data.connectivity.download_connectivity()."
        )
        raise ValueError(msg)
    _NOTES[key] = str((kept or {}).get("note") or "")
    return get_native_namespace().DataFrame(columns)
