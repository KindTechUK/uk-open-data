"""
Statutory homelessness by local authority

Loads the latest quarter of the Ministry of Housing, Communities and Local
Government's detailed local authority-level tables on statutory homelessness,
for every council in England:

- the households a council found to be owed a prevention or relief duty in
  the quarter (table A1), and
- the households in temporary accommodation it arranged, on the last day of
  the quarter (table TA1).

    >>> from uk_open_data.homelessness import load_homelessness
    >>> councils = load_homelessness()
    >>> councils[["geography_name", "households_in_temporary_accommodation"]]

MHCLG publishes a new spreadsheet every quarter, at a new address, so the
loader finds the latest one through the gov.uk content API. A council that
sent no figures for the quarter has none, never zero.

Published under the Open Government Licence v3.0:
https://www.gov.uk/government/statistical-data-sets/live-tables-on-homelessness
"""

import re
from functools import lru_cache
from typing import Any

import narwhals.stable.v2 as nw

from uk_open_data import _caches, _http
from uk_open_data._frames import dicts_to_frame, read_spreadsheet_rows

LIVE_TABLES_PAGE = (
    "https://www.gov.uk/government/statistical-data-sets/live-tables-on-homelessness"
)
# The same page, as the gov.uk content API describes it, with its files.
CONTENT_API_URL = (
    "https://www.gov.uk/api/content/government/statistical-data-sets/"
    "live-tables-on-homelessness"
)
MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
# The title of a quarter's file, such as "Detailed local authority level
# tables: April to June 2026 (revised)". A year's file names a financial year.
_QUARTER = re.compile(
    r"Detailed local authority level tables: "
    r"(?P<quarter>[A-Z][a-z]+ to (?P<last>[A-Z][a-z]+) (?P<year>\d{4}))\b"
)
# The files the loader can read.
SPREADSHEETS = (".ods", ".xlsx")
# Each table's header row starts with this, below a title of a few lines.
HEADER = "Organisation Identification Code"
NAME = "Area Name"
# The counts read: the column each becomes, from a table and its heading, with
# line breaks and note marks taken out of the heading.
COUNTS = {
    "households_owed_a_duty": (
        "A1",
        "Assessed as owed a duty Owed a prevention or relief duty Total",
    ),
    "households_in_temporary_accommodation": ("TA1", "Households in TA Total"),
}
# Councils' codes: unitary authorities, districts, metropolitan districts and
# London boroughs. Rows for England and its regions are left out.
COUNCILS = ("E06", "E07", "E08", "E09")
_NOTE = re.compile(r"\[note \d+\]")


def load_homelessness() -> Any:
    """Load the latest quarter's statutory homelessness figures for each council.

    The figures are fetched once and held in memory for the rest of the
    session: :func:`clear_cache` forgets them.

    Returns:
        A pandas or polars DataFrame, whichever is installed, with one row per
        council in England: ``geography_code``, ``geography_name``,
        ``quarter`` (such as "April to June 2026"),
        ``households_owed_a_duty`` and
        ``households_in_temporary_accommodation``. A count is missing (null)
        where the council sent no figures for the quarter or MHCLG held them
        back, never zero.

    Raises:
        ValueError: If the page lists no quarter's file, or a table or column
            this reads has moved or changed.
        requests.RequestException: If the page or the file cannot be fetched.
    """
    # A copy, so a caller that changes its table does not change the next one.
    return _latest().clone().to_native()


@_caches.register
def clear_cache() -> None:
    """Forget the figures fetched earlier in this session, to fetch them again."""
    _latest.cache_clear()


@lru_cache(maxsize=1)
def _latest() -> nw.DataFrame:
    """Fetch the latest quarter's figures, once until the cache is cleared."""
    quarter, url = _latest_quarter()
    counts = _read_counts(_http.get(url).content, quarter)
    return nw.from_native(counts, eager_only=True)


def _latest_quarter() -> tuple[str, str]:
    """Find the latest quarter's file on the page.

    Returns:
        The quarter, such as "April to June 2026", and the file's address.
    """
    page = _http.get(CONTENT_API_URL).json()
    try:
        attachments = list(page["details"]["attachments"])
    except (KeyError, TypeError):
        attachments = []
    found = [
        listed
        for attachment in attachments
        if (listed := _quarter_file(attachment)) is not None
    ]
    if not found:
        raise ValueError(_changed(f"{LIVE_TABLES_PAGE} lists no quarter's tables"))
    *_, quarter, url = max(found)
    return quarter, url


def _quarter_file(attachment: Any) -> tuple[tuple[int, int], bool, str, str] | None:
    """Read one file the page lists, when it is a quarter's tables.

    Returns:
        When the quarter ends, as year and month; whether the file is a
        revision, which replaces the first file for the same quarter; the
        quarter; and the file's address. None for any other file.
    """
    if not isinstance(attachment, dict):
        return None
    title = str(attachment.get("title", ""))
    url = str(attachment.get("url") or "")
    match = _QUARTER.match(title)
    if (
        match is None
        or match["last"] not in MONTHS
        or "accessible" in title.lower()
        or not url.lower().endswith(SPREADSHEETS)
    ):
        return None
    ends = (int(match["year"]), MONTHS.index(match["last"]))
    return ends, "revised" in title.lower(), match["quarter"], url


def _read_counts(content: bytes, quarter: str) -> Any:
    """Read each count from its table and set them side by side, by council."""
    councils: dict[str, dict[str, Any]] = {}
    for column, (sheet, heading) in COUNTS.items():
        for code, name, value in _table_column(content, sheet, heading):
            council = councils.setdefault(
                code,
                {"geography_code": code, "geography_name": name, "quarter": quarter}
                | dict.fromkeys(COUNTS),
            )
            council[column] = value
    return dicts_to_frame(list(councils.values()))


def _table_column(
    content: bytes, sheet: str, heading: str
) -> list[tuple[str, str, float | None]]:
    """Read one column of a table: each council's code, name and count."""
    try:
        rows = read_spreadsheet_rows(content, sheet, HEADER)
    except ValueError as error:
        raise ValueError(_changed(f"table {sheet} could not be found")) from error
    headings = {_plain(name): name for name in rows[0]} if rows else {}
    if NAME not in headings or heading not in headings:
        raise ValueError(_changed(f"table {sheet} has no column '{heading}'"))
    councils = [
        (str(row[HEADER]), str(row[headings[NAME]]), _count(row[headings[heading]]))
        for row in rows
        if str(row[HEADER]).startswith(COUNCILS)
    ]
    if not councils:
        raise ValueError(_changed(f"table {sheet} lists no council"))
    return councils


def _plain(heading: str) -> str:
    """A heading without its line breaks and note marks."""
    return " ".join(_NOTE.sub("", heading).split())


def _count(value: Any) -> float | None:
    """A count as a number, or None where MHCLG marks it missing or held back."""
    if isinstance(value, int | float) and not isinstance(value, bool):
        return float(value)
    return None


def _changed(what: str) -> str:
    """Say that MHCLG's tables have changed, and what was found."""
    return (
        f"MHCLG's statutory homelessness tables could not be read: {what}. "
        "They may have moved or changed."
    )
