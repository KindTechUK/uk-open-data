"""
Asylum seekers in receipt of Home Office support, by local authority

Loads table Asy_D11 of the Home Office's immigration system statistics: the
people seeking asylum, main applicants and their dependants, who were in
receipt of Home Office support on the last day of a quarter, in each council
in the United Kingdom, by type of support and of accommodation.

    >>> from uk_open_data.asylum import load_asylum_support
    >>> people = load_asylum_support("latest")
    >>> people.groupby("geography_name")["people"].sum()

The quarter must be named, as "latest", a date as the Home Office writes it,
such as "30 Jun 2026", or "all", so that code says which figures it reads: the
latest changes every quarter.

The Home Office publishes a new workbook every quarter, at a new address, so
the loader finds the latest one through the gov.uk content API, by its title.

Published under the Open Government Licence v3.0:
https://www.gov.uk/government/statistical-data-sets/immigration-system-statistics-data-tables
"""

import re
from datetime import date, datetime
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

DATA_TABLES_PAGE = (
    "https://www.gov.uk/government/statistical-data-sets/"
    "immigration-system-statistics-data-tables"
)
# The same page, as the gov.uk content API describes it, with its files.
CONTENT_API_URL = _govuk.content_url(DATA_TABLES_PAGE)
# The start of the workbook's title, which ends with the period, such as
# ", year ending September 2026". The page also lists a workbook of support
# without councils, whose title starts the same up to "by local authority".
TITLE = (
    "Asylum seekers in receipt of Home Office support by local authority "
    "detailed datasets"
)
SHEET = "Data_Asy_D11"
# The columns read, by their headings with marks such as "(as at...)" taken
# out, and the names they take.
COLUMNS = {
    "LAD Code": "geography_code",
    "Local Authority": "geography_name",
    "Date": "date",
    "Support Type": "support_type",
    "Accommodation Type": "accommodation_type",
    "People": "people",
}
# The header row starts with the date's heading.
HEADER = "Date"
# How the Home Office writes a date, such as "30 Sep 2026".
DATE_FORMAT = "%d %b %Y"
LATEST = "latest"
ALL = "all"
# A council's code. Section 4 support before 2018 has no council: the Home
# Office writes "N/A - Section 4 (pre-2018)" in its place.
_COUNCIL_CODE = re.compile(r"[ENSW]\d{8}")


def load_asylum_support(quarter: str) -> Any:
    """Load the people seeking asylum on Home Office support, by council.

    The workbook is fetched once and held in memory for the rest of the
    session: :func:`clear_cache` forgets it.

    Args:
        quarter: Which quarter's figures to read: "latest", the date a quarter
            ends as the Home Office writes it, such as "30 Jun 2026", or "all"
            for every quarter since 2014. There is no default, so code says
            which it reads.

    Returns:
        A pandas or polars DataFrame, whichever is installed, with a row for
        each council, type of support and type of accommodation on each date:
        ``geography_code``, ``geography_name``, ``date`` (such as "30 Sep
        2026"), ``support_type`` (such as "Section 95"),
        ``accommodation_type`` (such as "Dispersal Accommodation") and
        ``people``. Councils in every nation of the United Kingdom are listed,
        with the codes the Home Office gives them. Section 4 support before
        2018 has no council, so its code and name are missing (null).

    Raises:
        ValueError: If ``quarter`` names no quarter the tables hold, the page
            lists no such workbook, or the sheet or a column this reads has
            moved or changed.
        requests.RequestException: If the page or the workbook cannot be
            fetched.
    """
    wanted = _wanted(quarter)
    table = _every_quarter()
    # A copy, so a caller that changes its table does not change the next one.
    # Filtering makes a new table already.
    if wanted == ALL:
        return table.clone().to_native()
    dates = sorted(table["date"].unique().to_list(), key=_day)
    chosen = dates[-1] if wanted == LATEST else _held(wanted, dates)
    # Numbered from 0 in pandas, as a table read on its own would be.
    return nw.maybe_reset_index(table.filter(nw.col("date") == chosen)).to_native()


@_caches.register
def clear_cache() -> None:
    """Forget the figures fetched earlier in this session, to fetch them again."""
    _every_quarter.cache_clear()


def _wanted(quarter: str) -> str:
    """Read the quarter asked for, before anything is fetched.

    Returns:
        "latest", "all", or a date as the Home Office writes it.

    Raises:
        ValueError: If it is none of these.
    """
    said = " ".join(quarter.split()).casefold()
    if said in (LATEST, ALL):
        return said
    try:
        return _day(said).strftime(DATE_FORMAT)
    except ValueError:
        msg = (
            f"quarter must be '{LATEST}', '{ALL}', or the date a quarter ends, "
            f"such as '30 Jun 2026', not '{quarter}'."
        )
        raise ValueError(msg) from None


def _held(asked: str, dates: list[str]) -> str:
    """Return ``asked`` when the tables hold it, or say which dates they hold.

    Args:
        asked: The date asked for.
        dates: The dates the tables hold, earliest first.
    """
    if asked in dates:
        return asked
    msg = (
        f"The Home Office's tables have no quarter ending {asked}. They run "
        f"from {dates[0]} to {dates[-1]}, a quarter ending on 31 Mar, 30 Jun, "
        "30 Sep or 31 Dec."
    )
    raise ValueError(msg)


def _day(text: str) -> datetime:
    """A date as the Home Office writes it, such as "30 Sep 2026"."""
    return datetime.strptime(text, DATE_FORMAT)


def _date_text(cell: Any) -> str | None:
    """A date cell as the Home Office writes it, or None if it holds no date.

    A date the sheet keeps as a date, not as text, is written as the Home
    Office writes it, so only text is read to check it.
    """
    if isinstance(cell, date):
        return cell.strftime(DATE_FORMAT)
    text = text_or_blank(cell)
    try:
        _day(text)
    except ValueError:
        return None
    return text


@lru_cache(maxsize=1)
def _every_quarter() -> nw.DataFrame:
    """Fetch every quarter's figures, once until the cache is cleared."""
    content = _http.get(_latest_file()).content
    return nw.from_native(_read_rows(content), eager_only=True)


def _latest_file() -> str:
    """Find the address of the latest workbook on the page."""
    files = [
        url
        for attachment in _govuk.attachments(_govuk.page(DATA_TABLES_PAGE))
        if str(attachment.get("title", "")).startswith(TITLE)
        and (url := str(attachment.get("url") or ""))
    ]
    if not files:
        raise ValueError(_changed(f"{DATA_TABLES_PAGE} lists no '{TITLE}'"))
    return files[0]


def _read_rows(content: bytes) -> Any:
    """Read every row of the dataset sheet, in the columns the loader names."""
    try:
        rows = read_spreadsheet_rows(content, SHEET, HEADER)
    except ValueError as error:
        raise ValueError(_changed(f"sheet {SHEET} could not be found")) from error
    headings = {plain_heading(name): name for name in rows[0]} if rows else {}
    missing = [heading for heading in COLUMNS if heading not in headings]
    if missing:
        raise ValueError(_changed(f"sheet {SHEET} has no column '{missing[0]}'"))
    # A row without a date, such as a note below the figures, is left out.
    read = [row for row in (_row(cells, headings) for cells in rows) if row["date"]]
    if not read:
        raise ValueError(_changed(f"sheet {SHEET} has no rows"))
    return dicts_to_frame(read)


def _row(row: dict[str, Any], headings: dict[str, str]) -> dict[str, Any]:
    """One row, in the loader's columns, with no council where there is none."""
    cells = {name: row[headings[heading]] for heading, name in COLUMNS.items()}
    code = text_or_blank(cells["geography_code"])
    council = _COUNCIL_CODE.fullmatch(code) is not None
    return {
        "geography_code": code if council else None,
        "geography_name": text_or_blank(cells["geography_name"]) if council else None,
        "date": _date_text(cells["date"]),
        "support_type": text_or_blank(cells["support_type"]),
        "accommodation_type": text_or_blank(cells["accommodation_type"]),
        "people": number_or_none(cells["people"]),
    }


def _changed(what: str) -> str:
    """Say that the Home Office's tables have changed, and what was found."""
    return (
        "The Home Office's asylum support tables could not be read: "
        f"{what}. They may have moved or changed."
    )
