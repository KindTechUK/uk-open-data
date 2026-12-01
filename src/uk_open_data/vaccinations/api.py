"""
Childhood vaccinations by upper-tier council

Loads the latest year of the UK Health Security Agency's Cover of Vaccination
Evaluated Rapidly (COVER) statistics for every upper-tier council in England:
how many children reached 12 months, 24 months and 5 years old during the
year, and how many of them had each routine vaccine by then.

    >>> from uk_open_data.vaccinations import load_vaccinations
    >>> table = load_vaccinations()
    >>> table[["geography_name", "age", "vaccine", "not_vaccinated"]]

The table has a row for each council, age and vaccine, such as MMR1, the first
dose of the measles, mumps and rubella vaccine, at 24 months. Upper-tier
councils are counties, and the councils that are their own upper tier, such
as London boroughs. UKHSA counts the City of London in Hackney's figures, the
Isles of Scilly in Cornwall's and Rutland in Leicestershire's: see
:data:`INCLUDED_IN`. Councils have the codes UKHSA gives them, some older than
today's, such as Sheffield's E08000019.

UKHSA publishes each year's figures on a page of their own, at a new address,
so the loader finds the latest through the gov.uk content API. A figure UKHSA
does not give is missing, never zero.

Published under the Open Government Licence v3.0:
https://www.gov.uk/government/collections/cover-of-vaccination-evaluated-rapidly-cover-programme-statistics
"""

import re
from functools import lru_cache
from typing import Any

import narwhals.stable.v2 as nw

from uk_open_data import _caches, _govuk, _http
from uk_open_data._frames import (
    dicts_to_frame,
    number_or_none,
    plain_heading,
    read_spreadsheet_rows,
    text_or_blank,
)

COLLECTION_PAGE = (
    "https://www.gov.uk/government/collections/"
    "cover-of-vaccination-evaluated-rapidly-cover-programme-statistics"
)
# The same page, as the gov.uk content API describes it, with its documents.
CONTENT_API_URL = _govuk.content_url(COLLECTION_PAGE)
# The collection's group that lists the latest year's release first.
ANNUAL_RELEASES = "COVER annual reports"
# The year a release's title names, as "...: April 2025 to March 2026".
_YEAR = re.compile(r"April \d{4} to March \d{4}")
# The release's file of tables, as "cover-annual-data-tables-2025-to-2026.ods".
# The release also has a file of figures by GP practice.
DATA_TABLES = "data-tables"
SPREADSHEET = ".ods"
# The tables of numbers by upper-tier council: at 12 months, 24 months and 5
# years. Each table's header row starts with CODE, below a title and notes.
SHEETS = ("T4b_UTLA12m", "T5b_UTLA24m", "T6b_UTLA5y")
CODE = "Code"
NAME = "Upper tier local authority"
# A table's count of children, as "Number of children aged 24 months". The
# count of those vaccinated with each vaccine adds its name, as "Number of
# children aged 24 months vaccinated MMR1".
_CHILDREN = re.compile(r"Number of children aged (?P<age>\d+ (?:months|years))")
VACCINATED = " vaccinated "
COLUMNS = (
    "geography_code",
    "geography_name",
    "year",
    "age",
    "vaccine",
    "children",
    "vaccinated",
    "not_vaccinated",
)
# Upper-tier councils' codes: unitary authorities, metropolitan districts,
# London boroughs and counties. Rows for England and its regions are left out.
COUNCILS = ("E06", "E08", "E09", "E10")
# Areas UKHSA counts in another's figures, by its notes 18 to 20, as (the area,
# the area whose figures include it).
INCLUDED_IN = (
    ("E09000001", "E09000012"),  # City of London, in Hackney
    ("E06000053", "E06000052"),  # Isles of Scilly, in Cornwall
    ("E06000017", "E10000018"),  # Rutland, in Leicestershire
)
# A figure UKHSA corrected after release is text, as "4,647 [note 25]".
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def load_vaccinations() -> Any:
    """Load the latest year's childhood vaccinations in each upper-tier council.

    The figures are fetched once and held in memory for the rest of the
    session: :func:`clear_cache` forgets them.

    Returns:
        A pandas or polars DataFrame, whichever is installed, with a row for
        each upper-tier council in England, age and vaccine:
        ``geography_code``, ``geography_name``, ``year`` (such as "April 2025
        to March 2026"), ``age`` ("12 months", "24 months" or "5 years"),
        ``vaccine`` (as UKHSA names it, such as "MMR1" or "MenB booster"),
        ``children`` (who reached that age during the year), ``vaccinated``
        (those of them who had the vaccine by then) and ``not_vaccinated``
        (those who had not). A figure is missing (null) where UKHSA gives
        none, never zero.

    Raises:
        ValueError: If the collection lists no annual release, the release has
            no file of tables, or a table or column this reads has moved or
            changed.
        requests.RequestException: If a page or the file cannot be fetched.
    """
    # A copy, so a caller that changes its table does not change the next one.
    return _latest().clone().to_native()


@_caches.register
def clear_cache() -> None:
    """Forget the figures fetched earlier in this session, to fetch them again."""
    _latest.cache_clear()


@lru_cache(maxsize=1)
def _latest() -> nw.DataFrame:
    """Fetch the latest year's figures, once until the cache is cleared."""
    year, url = _release()
    content = _http.get(url).content
    councils = [row for sheet in SHEETS for row in _table(content, sheet, year)]
    if not councils:
        raise ValueError(_changed("the tables list no council"))
    return nw.from_native(dicts_to_frame(councils), eager_only=True)


def _release() -> tuple[str, str]:
    """Find the year the latest release is for, and its file of tables."""
    release = _govuk.latest_release(COLLECTION_PAGE, ANNUAL_RELEASES)
    if release is None:
        raise ValueError(_changed(f"{COLLECTION_PAGE} lists no annual release"))
    year = _YEAR.search(str(release.get("title", "")))
    if year is None:
        raise ValueError(_changed("the annual release names no year"))
    files = [
        url
        for url in _govuk.attachment_urls(release, SPREADSHEET)
        if DATA_TABLES in url
    ]
    if not files:
        raise ValueError(_changed("the annual release has no file of tables"))
    return year[0], files[0]


def _table(content: bytes, sheet: str, year: str) -> list[dict[str, Any]]:
    """Read one table: each council's children, and those vaccinated, by vaccine."""
    try:
        rows = read_spreadsheet_rows(content, sheet, _is_header)
    except ValueError as error:
        raise ValueError(_changed(f"table {sheet} could not be found")) from error
    headings = {
        plain_heading(heading): heading for heading in (rows[0] if rows else {})
    }
    cohort = next(filter(None, map(_CHILDREN.fullmatch, headings)), None)
    if cohort is None or NAME not in headings:
        raise ValueError(
            _changed(f"table {sheet} has no column of councils or of children")
        )
    vaccines = {
        plain.removeprefix(f"{cohort[0]}{VACCINATED}"): heading
        for plain, heading in headings.items()
        if plain.startswith(f"{cohort[0]}{VACCINATED}")
    }
    if not vaccines:
        raise ValueError(
            _changed(f"table {sheet} has no column of children vaccinated")
        )
    councils = []
    for row in rows:
        code = text_or_blank(row[headings[CODE]])
        if not code.startswith(COUNCILS):
            continue
        children = _count(row[headings[cohort[0]]])
        for vaccine, heading in vaccines.items():
            vaccinated = _count(row[heading])
            councils.append(
                dict.fromkeys(COLUMNS)
                | {
                    "geography_code": code,
                    "geography_name": text_or_blank(row[headings[NAME]]),
                    "year": year,
                    "age": cohort["age"],
                    "vaccine": vaccine,
                    "children": children,
                    "vaccinated": vaccinated,
                    "not_vaccinated": _less(children, vaccinated),
                }
            )
    return councils


def _is_header(cells: list[Any]) -> bool:
    """Whether a row is a table's header, whatever note its first cell has."""
    return bool(cells) and plain_heading(text_or_blank(cells[0])) == CODE


def _count(cell: Any) -> float | None:
    """A cell as a count, or None where it holds none, such as "[x]".

    A figure corrected after release is text with a mark, as "4,647 [note
    25]", and is read as its number.
    """
    if not isinstance(cell, str):
        return number_or_none(cell)
    text = plain_heading(cell).replace(",", "")
    return float(text) if _NUMBER.fullmatch(text) else None


def _less(children: float | None, vaccinated: float | None) -> float | None:
    """The children not vaccinated, or None where either figure is missing."""
    return None if children is None or vaccinated is None else children - vaccinated


def _changed(what: str) -> str:
    """Say that UKHSA's statistics have changed, and what was found."""
    return (
        "UKHSA's childhood vaccination (COVER) statistics could not be read: "
        f"{what}. They may have moved or changed."
    )
