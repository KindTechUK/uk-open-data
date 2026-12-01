"""
Police recorded crime by community safety partnership

Loads the latest year of police recorded crime for every community safety
partnership in England and Wales, as the Office for National Statistics
publishes it in its "Crime in England and Wales: Police Force Area data
tables": the number of offences of each kind.

    >>> from uk_open_data.crime import load_crime
    >>> partnerships = load_crime()
    >>> partnerships[["geography_name", "total_recorded_crime"]]

A community safety partnership is a council, or a few councils, working with
the police on crime. Most are one council. The figures count offences the
police recorded, not victims, and leave out fraud. Offences the police could
not place in a partnership, which ONS lists as "Unassigned", are left out.

Where ONS marks a partnership with a note that says its offences are recorded
as "Unassigned", its own figures are a few stray offences: in the year ending
June 2026, ONS says so of five Kent partnerships. Such a partnership's figures
are missing (null), never the published number. A note about anything else
leaves the figures as they are.

ONS publishes a new edition each quarter, so the loader finds the latest
through the JSON the ONS website gives for each page.

Published under the Open Government Licence v3.0:
https://www.ons.gov.uk/peoplepopulationandcommunity/crimeandjustice/datasets/policeforceareadatatables
"""

import re
from functools import lru_cache
from typing import Any

import narwhals.stable.v2 as nw

from uk_open_data import _caches, _govuk, _http
from uk_open_data._frames import (
    dicts_to_frame,
    marked_number_or_none,
    number_or_none,
    plain_heading,
    read_spreadsheet_rows,
    text_or_blank,
)

ONS_WEBSITE = "https://www.ons.gov.uk"
DATASET_PAGE = (
    f"{ONS_WEBSITE}/peoplepopulationandcommunity/crimeandjustice/datasets/"
    "policeforceareadatatables"
)
SPREADSHEET = ".xlsx"
# The table of offences by partnership, under a title and notes. Its header
# row starts with this.
SHEET = "Table C2"
HEADER = "Police Force Area code"
FORCE = "Police Force Area name"
CODE = "Community Safety Partnership code"
NAME = "Community Safety Partnership name"
# The last column before the offences.
BEFORE_OFFENCES = "Local Authority name"
# The offences the needs read, so a table that loses one has changed.
NEEDED = ("total_recorded_crime", "violence_against_the_person")
# The columns every partnership has before its offences.
FIXED = ("geography_code", "geography_name", "police_force_area", "year")
# The notes on the table by partnership. A partnership marked with a note
# that says its offences are "recorded under an unassigned" group, as ONS
# words it, has none of its own. Other notes mention "unassigned" offences
# without taking a partnership's away.
NOTES = "Notes - CSP"
NOTE_NUMBER = "Note number"
NOTE_TEXT = "Note text"
UNASSIGNED = "recorded under an unassigned"
# Partnerships' codes in England and Wales. Each force's total, and its
# "Unassigned" row, have none.
PARTNERSHIPS = ("E22", "W14")
# A mark, such as "[note 5]", on a partnership's row.
_MARK = re.compile(r"\[[^\]]*\]")


def load_crime() -> Any:
    """Load the latest year's police recorded crime in each partnership.

    The figures are fetched once and held in memory for the rest of the
    session: :func:`clear_cache` forgets them.

    Returns:
        A pandas or polars DataFrame, whichever is installed, with one row per
        community safety partnership in England and Wales:
        ``geography_code``, ``geography_name``, ``police_force_area``,
        ``year`` (such as "year ending June 2026"), then one column per kind
        of offence, named from ONS's heading: ``total_recorded_crime`` (which
        leaves out fraud), ``violence_against_the_person``, ``robbery``,
        ``shoplifting`` and the rest. A figure is missing (null) where ONS
        gives none, or notes that the partnership's offences are recorded as
        "Unassigned".

    Raises:
        ValueError: If the dataset lists no edition, the edition has no
            spreadsheet, or the table or a column this reads has moved or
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
    year, url = _latest_file()
    partnerships = _read_partnerships(_http.get(url).content, year)
    return nw.from_native(dicts_to_frame(partnerships), eager_only=True)


def _latest_file() -> tuple[str, str]:
    """Find the latest edition's name and the address of its spreadsheet.

    The dataset's page lists its editions, the latest first.
    """
    editions = _govuk.listed(_json(DATASET_PAGE), "datasets")
    uri = editions[0].get("uri") if editions and isinstance(editions[0], dict) else None
    if not isinstance(uri, str):
        raise ValueError(_changed(f"{DATASET_PAGE} lists no edition"))
    edition = _json(f"{ONS_WEBSITE}{uri}")
    description = edition.get("description")
    named = description.get("edition") if isinstance(description, dict) else None
    # As a sentence says it: "year ending June 2026".
    year = str(named or "")[:1].lower() + str(named or "")[1:]
    files = (
        str(download.get("file"))
        for download in _govuk.listed(edition, "downloads")
        if isinstance(download, dict)
        and str(download.get("file") or "").lower().endswith(SPREADSHEET)
    )
    spreadsheet = next(files, None)
    if not year or spreadsheet is None:
        raise ValueError(_changed(f"the edition at {uri} has no spreadsheet"))
    return year, f"{ONS_WEBSITE}/file?uri={uri}/{spreadsheet}"


def _json(page: str) -> dict[str, Any]:
    """A page of the ONS website, as the JSON the website gives for it."""
    described = _http.get(f"{page}/data").json()
    return described if isinstance(described, dict) else {}


def _read_partnerships(content: bytes, year: str) -> list[dict[str, Any]]:
    """Read each partnership's offences from the table."""
    try:
        rows = read_spreadsheet_rows(content, SHEET, HEADER)
    except ValueError as error:
        raise ValueError(_changed(f"'{SHEET}' could not be found")) from error
    header = list(rows[0]) if rows else []
    plain = [plain_heading(heading) for heading in header]
    headings = dict(zip(plain, header, strict=True))
    for heading in (FORCE, CODE, NAME, BEFORE_OFFENCES):
        if heading not in headings:
            raise ValueError(_changed(f"'{SHEET}' has no column '{heading}'"))
    offences = _offences(plain, header)
    lost = [column for column in NEEDED if column not in offences]
    if lost:
        raise ValueError(_changed(f"'{SHEET}' has no column for {', '.join(lost)}"))
    unassigned = _unassigned_notes(content)
    partnerships = [
        _partnership(row, headings, offences, year, unassigned)
        for row in rows
        if text_or_blank(row[headings[CODE]]).startswith(PARTNERSHIPS)
    ]
    if not partnerships:
        raise ValueError(_changed(f"'{SHEET}' lists no partnership"))
    return partnerships


def _partnership(
    row: dict[str, Any],
    headings: dict[str, str],
    offences: dict[str, str],
    year: str,
    unassigned: set[str],
) -> dict[str, Any]:
    """One partnership's code, name and offences.

    Its offences are missing when it is marked with a note in ``unassigned``,
    one that says its offences are recorded as "Unassigned".
    """
    force = text_or_blank(row[headings[FORCE]])
    name = text_or_blank(row[headings[NAME]])
    marks = {mark.lower() for mark in _MARK.findall(f"{force} {name}")}
    noted = bool(marks & unassigned)
    return {
        "geography_code": text_or_blank(row[headings[CODE]]),
        "geography_name": _unmarked(name),
        "police_force_area": _unmarked(force),
        "year": year,
    } | {
        column: None if noted else _count(row[heading])
        for column, heading in offences.items()
    }


def _unmarked(text: str) -> str:
    """A name without its marks, such as "Kent [note 5]" for Kent."""
    return " ".join(_MARK.sub("", text).split())


def _offences(plain: list[str], header: list[str]) -> dict[str, str]:
    """Each offence's column, and its heading as the table gives it.

    Raises:
        ValueError: If two offences would share a column, or one would have
            none, such as when ONS adds a total that includes fraud beside
            the one that leaves it out.
    """
    start = plain.index(BEFORE_OFFENCES) + 1
    columns = [_column(heading) for heading in plain[start:]]
    if len(set(columns)) < len(columns) or "" in columns or set(columns) & set(FIXED):
        msg = f"'{SHEET}' has offences whose columns cannot be told apart"
        raise ValueError(_changed(msg))
    return dict(zip(columns, header[start:], strict=True))


def _count(cell: Any) -> float | None:
    """A cell as a count of offences, or None where it holds none.

    A figure written as text with a mark, such as "1,234 [r]", is read as its
    number. ONS notes that a partnership can have a negative number, when a
    force moves or cancels offences between years. That is no count, so it is
    missing too.
    """
    count = marked_number_or_none(cell)
    return None if count is None or count < 0 else count


def _unassigned_notes(content: bytes) -> set[str]:
    """The marks of the notes that say offences are recorded as "Unassigned".

    In the year ending June 2026, note 5 says the offences of five Kent
    partnerships "are recorded under an unassigned CSP group", so this gives
    "[note 5]". A note about something else, such as an undercount of one
    kind of offence, or more offences than usual left unassigned, takes no
    partnership's figures away.
    """
    try:
        rows = read_spreadsheet_rows(content, NOTES, NOTE_NUMBER)
    except ValueError as error:
        raise ValueError(_changed(f"'{NOTES}' could not be found")) from error
    return {
        f"[note {int(number)}]"
        for row in rows
        if (number := number_or_none(row.get(NOTE_NUMBER))) is not None
        and UNASSIGNED in text_or_blank(row.get(NOTE_TEXT)).lower()
    }


def _column(heading: str) -> str:
    """The column an offence becomes, from its heading without marks.

    Example: "Violence against the person" becomes
    ``violence_against_the_person``.
    """
    return re.sub(r"[^a-z0-9]+", "_", heading.lower()).strip("_")


def _changed(what: str) -> str:
    """Say that ONS's tables have changed, and what was found."""
    return (
        "ONS's police recorded crime tables could not be read: "
        f"{what}. They may have moved or changed."
    )
