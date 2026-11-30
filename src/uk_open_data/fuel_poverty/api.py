"""
Sub-regional fuel poverty by local authority

Loads the Department for Energy Security and Net Zero's sub-regional fuel
poverty statistics for every council in England: the households there, and
those in fuel poverty, in one year.

    >>> from uk_open_data.fuel_poverty import load_fuel_poverty
    >>> councils = load_fuel_poverty()
    >>> councils[["geography_name", "households_in_fuel_poverty"]]

A household is fuel poor, by the Low Income Low Energy Efficiency measure,
when its home has an energy efficiency rating of band D or below and paying to
heat it would leave the household with an income below the poverty line. The
figures are modelled estimates, published as Official Statistics in
Development.

DESNZ publishes each year's figures on a page of their own, and its collection
does not always list the latest, so the loader reads the edition at
:data:`RELEASE_PAGE`. A new edition, each May, means changing that address.

Published under the Open Government Licence v3.0.
"""

import re
from functools import lru_cache
from typing import Any

import narwhals.stable.v2 as nw

from uk_open_data import _caches, _http
from uk_open_data._frames import dicts_to_frame, read_spreadsheet_rows

# The edition read: the 2026 release, of figures for 2024.
RELEASE_PAGE = (
    "https://www.gov.uk/government/statistics/"
    "sub-regional-fuel-poverty-data-2026-2024-data"
)
# The same page, as the gov.uk content API describes it, with its files.
CONTENT_API_URL = RELEASE_PAGE.replace("gov.uk/", "gov.uk/api/content/", 1)
# The page's title names the year the figures are for: "(2024 data)".
_YEAR = re.compile(r"\((?P<year>\d{4}) data\)")
# The files read: the first that holds the table. The page lists the same
# tables as ODS too.
SPREADSHEET = ".xlsx"
# The table by local authority. Its header row starts with this, below a
# title and a blank line.
SHEET = "Table 2"
HEADER = "Local Authority code [Note 4]"
# Where a council's name is: a district's in the first of these columns, and a
# unitary authority's in the second, where the first is blank.
NAMES = ("Local Authority District", "County or Unitary Authority")
# The figures read: the column each becomes, from its heading.
FIGURES = {
    "households": "Number of households",
    "households_in_fuel_poverty": "Number of households in fuel poverty",
    "share_in_fuel_poverty": "Proportion of households fuel poor (%)",
}
# Councils' codes: unitary authorities, districts, metropolitan districts and
# London boroughs. Rows for England, its regions and counties are left out, so
# no household is counted twice.
COUNCILS = ("E06", "E07", "E08", "E09")
# A figure given as text, such as "12,345" once its commas are taken out.
_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def load_fuel_poverty() -> Any:
    """Load the households in fuel poverty in each council in England.

    The figures are fetched once and held in memory for the rest of the
    session: :func:`clear_cache` forgets them.

    Returns:
        A pandas or polars DataFrame, whichever is installed, with one row per
        council in England: ``geography_code``, ``geography_name``, ``year``
        (such as 2024), ``households``, ``households_in_fuel_poverty`` and
        ``share_in_fuel_poverty``, a percentage from 0 to 100. A figure is
        missing (null) where DESNZ gives none, never zero.

    Raises:
        ValueError: If the page lists no spreadsheet, or the table or a column
            this reads has moved or changed, or the table gives no figures.
        requests.RequestException: If the page or the file cannot be fetched.
    """
    # A copy, so a caller that changes its table does not change the next one.
    return _tables().clone().to_native()


@_caches.register
def clear_cache() -> None:
    """Forget the figures fetched earlier in this session, to fetch them again."""
    _tables.cache_clear()


@lru_cache(maxsize=1)
def _tables() -> nw.DataFrame:
    """Fetch the edition's figures, once until the cache is cleared."""
    year, urls = _release()
    return nw.from_native(_read_first(urls, year), eager_only=True)


def _release() -> tuple[int, list[str]]:
    """Find the year the edition is for, and its spreadsheets' addresses."""
    page = _http.get(CONTENT_API_URL).json()
    try:
        title = str(page["title"])
        attachments = list(page["details"]["attachments"])
    except (KeyError, TypeError):
        title, attachments = "", []
    year = _YEAR.search(title)
    if year is None:
        raise ValueError(_changed(f"{RELEASE_PAGE} names no year of data"))
    urls = [
        url
        for attachment in attachments
        if isinstance(attachment, dict)
        and (url := str(attachment.get("url") or "")).lower().endswith(SPREADSHEET)
    ]
    if not urls:
        raise ValueError(_changed(f"{RELEASE_PAGE} lists no {SPREADSHEET} file"))
    return int(year["year"]), urls


def _read_first(urls: list[str], year: int) -> Any:
    """Read the first spreadsheet, in the page's order, that holds the table.

    Raises:
        ValueError: The first spreadsheet's error, when none holds the table.
    """
    errors: list[ValueError] = []
    for url in urls:
        try:
            return _read_councils(_http.get(url).content, year)
        except ValueError as error:
            errors.append(error)
    raise errors[0]


def _read_councils(content: bytes, year: int) -> Any:
    """Read each council's row of the table by local authority."""
    try:
        rows = read_spreadsheet_rows(content, SHEET, HEADER)
    except ValueError as error:
        msg = _changed(f"'{SHEET}' or its header row could not be found")
        raise ValueError(msg) from error
    for heading in (*NAMES, *FIGURES.values()):
        if not rows or heading not in rows[0]:
            raise ValueError(_changed(f"'{SHEET}' has no column '{heading}'"))
    councils = [
        _council(row, year) for row in rows if _text(row[HEADER]).startswith(COUNCILS)
    ]
    if not councils:
        raise ValueError(_changed(f"'{SHEET}' lists no council"))
    if all(council["households_in_fuel_poverty"] is None for council in councils):
        raise ValueError(_changed(f"'{SHEET}' gives no figures"))
    return dicts_to_frame(councils)


def _council(row: dict[str, Any], year: int) -> dict[str, Any]:
    """One council's code, name and figures, from its row of the table."""
    name = next((_text(row[n]) for n in NAMES if _text(row[n])), "")
    return {
        "geography_code": _text(row[HEADER]),
        "geography_name": name,
        "year": year,
    } | {column: _number(row[heading]) for column, heading in FIGURES.items()}


def _text(value: Any) -> str:
    """A cell as text, with an empty cell blank."""
    return "" if value is None else str(value).strip()


def _number(value: Any) -> float | None:
    """A figure as a number, or None where the table gives none."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    text = _text(value).replace(",", "")
    return float(text) if _NUMBER.fullmatch(text) else None


def _changed(what: str) -> str:
    """Say that DESNZ's tables have changed, and what was found."""
    return (
        f"DESNZ's sub-regional fuel poverty tables could not be read: {what}. "
        "They may have moved or changed."
    )
