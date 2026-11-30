"""
Children in low income families by local authority

Loads the latest financial year of the Department for Work and Pensions'
children in low income families local area statistics, for every council in
the United Kingdom: how many children under 16 live in a family on relative
low income, and what share of the council's children they are, before
housing costs and after them.

    >>> from uk_open_data.low_income import load_low_income
    >>> councils = load_low_income()
    >>> councils[["geography_name", "children_before_housing_costs"]]

A family is on relative low income when its income, adjusted for its size, is
below 60% of the UK's median income that year. DWP counts a family only if it
claimed Child Benefit and Universal Credit, tax credits or Housing Benefit
during the year. Councils have the codes they had in April 2023.

DWP publishes a new release every year, at a new address, so the loader finds
the latest one through the gov.uk content API. A figure DWP does not give is
missing, never zero.

Published under the Open Government Licence v3.0:
https://www.gov.uk/government/collections/children-in-low-income-families-local-area-statistics
"""

import re
from functools import lru_cache
from typing import Any

import narwhals.stable.v2 as nw

from uk_open_data import _caches, _govuk, _http
from uk_open_data._frames import dicts_to_frame, number_or_none, read_spreadsheet_rows

GOV_UK = "https://www.gov.uk"
COLLECTION_PAGE = (
    f"{GOV_UK}/government/collections/"
    "children-in-low-income-families-local-area-statistics"
)
# The same page, as the gov.uk content API describes it.
COLLECTION_API_URL = _govuk.content_url(COLLECTION_PAGE)
# The collection's group that holds the latest release, and where on gov.uk a
# release's page is.
LATEST_RELEASE = "Latest release"
RELEASES = "/government/statistics/"
# The files the loader can read.
SPREADSHEETS = (".ods", ".xlsx")
# The tables read, of children in relative low income families by council, by
# the end of the names of the columns they become.
TABLES = {
    "before_housing_costs": "7_BHC_Relative_LA",
    "after_housing_costs": "2_AHC_Relative_LA",
}
COLUMNS = tuple(f"{kind}_{name}" for name in TABLES for kind in ("children", "share"))
# The headings read, with line breaks and marks taken out. Each table's header
# row starts with NAME, as "Local Authority [note 2]", below a title of a few
# lines. A count's heading and a share's start as below and name the year, as
# "Number of children FYE 2025" and "Percentage of children FYE 2025 (%)".
NAME = "Local Authority"
CODE = "Area Code"
COUNT = "Number of children"
SHARE = "Percentage of children"
# The financial year a heading names, such as "FYE 2025".
_YEAR = re.compile(r"FYE \d{4}")
# Councils' codes in England, Wales, Scotland and Northern Ireland. The row for
# the United Kingdom, and any for a region or nation, is left out.
COUNCILS = ("E06", "E07", "E08", "E09", "W06", "S12", "N09")
# DWP names a Welsh council in English and in Welsh, as "Cardiff / Caerdydd".
# The English name is kept, as ONS gives it, so a name matches other sources.
WELSH_NAME = " / "
# A mark in a heading, such as "[note 3]", "[p]", "(%)" or "(provisional)".
_MARK = re.compile(r"\[[^\]]*\]|\([^)]*\)")


def load_low_income() -> Any:
    """Load the latest year's children in low income families in each council.

    The figures are fetched once and held in memory for the rest of the
    session: :func:`clear_cache` forgets them.

    Returns:
        A pandas or polars DataFrame, whichever is installed, with one row per
        council in the United Kingdom: ``geography_code``, ``geography_name``,
        ``year`` (the financial year, such as "FYE 2025"),
        ``children_before_housing_costs``, ``share_before_housing_costs``,
        ``children_after_housing_costs`` and ``share_after_housing_costs``. A
        share is a percentage, from 0 to 100, of the council's children under
        16, such as 27.2. A figure is missing (null) where DWP gives none,
        never zero.

    Raises:
        ValueError: If the collection lists no latest release, the release has
            no spreadsheet, or a table or column this reads has moved or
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
    content = _http.get(_latest_file()).content
    return nw.from_native(_read_councils(content), eager_only=True)


def _latest_file() -> str:
    """Find the address of the latest release's spreadsheet."""
    release = _govuk.page(f"{GOV_UK}{_latest_release()}")
    files = [
        url
        for attachment in _govuk.attachments(release)
        if (url := str(attachment.get("url") or "")).lower().endswith(SPREADSHEETS)
    ]
    if not files:
        raise ValueError(_changed("the latest release has no spreadsheet"))
    return files[0]


def _latest_release() -> str:
    """Find the latest release's page in the collection, as a path on gov.uk.

    The collection's "Latest release" group names documents by their ids,
    and the collection's links give each document's path. The first that is
    a page of statistics is the release.
    """
    collection = _govuk.page(COLLECTION_PAGE)
    latest = [
        str(document)
        for group in _listed(collection, "details", "collection_groups")
        if isinstance(group, dict) and group.get("title") == LATEST_RELEASE
        for document in _listed(group, "documents")
    ]
    paths = {
        str(document.get("content_id")): str(document.get("base_path") or "")
        for document in _listed(collection, "links", "documents")
        if isinstance(document, dict)
    }
    releases = [
        path
        for document in latest
        if (path := paths.get(document, "")).startswith(RELEASES)
    ]
    if not releases:
        raise ValueError(_changed(f"{COLLECTION_PAGE} lists no latest release"))
    return releases[0]


def _listed(answer: Any, *keys: str) -> list[Any]:
    """A list in a content API answer, found by its keys, or none."""
    try:
        for key in keys:
            answer = answer[key]
        return list(answer)
    except (KeyError, TypeError):
        return []


def _read_councils(content: bytes) -> Any:
    """Read each table for the latest year they all have, by council."""
    tables = {name: _table(content, sheet) for name, sheet in TABLES.items()}
    years = set.intersection(*(_years(rows) for rows in tables.values()))
    if not years:
        raise ValueError(_changed("the tables have no year in common"))
    year = max(years)
    councils: dict[str, dict[str, Any]] = {}
    for name, rows in tables.items():
        for code, council, children, share in _figures(rows, TABLES[name], year):
            row = councils.setdefault(
                code,
                {"geography_code": code, "geography_name": council, "year": year}
                | dict.fromkeys(COLUMNS),
            )
            row[f"children_{name}"] = children
            row[f"share_{name}"] = share
    return dicts_to_frame(list(councils.values()))


def _table(content: bytes, sheet: str) -> list[dict[str, Any]]:
    """Read the rows of one table, below its header."""
    try:
        rows = read_spreadsheet_rows(content, sheet, _is_header)
    except ValueError as error:
        raise ValueError(_changed(f"table {sheet} could not be found")) from error
    if not rows:
        raise ValueError(_changed(f"table {sheet} lists no council"))
    return rows


def _is_header(cells: list[Any]) -> bool:
    """Whether a row is a table's header, whatever note its first cell has."""
    return bool(cells) and _plain(_text(cells[0])) == NAME


def _years(rows: list[dict[str, Any]]) -> set[str]:
    """The financial years a table has a count for, such as "FYE 2025"."""
    return set(_by_year(rows, COUNT))


def _by_year(rows: list[dict[str, Any]], start: str) -> dict[str, str]:
    """Each heading that starts with ``start``, as it is, by the year it names."""
    return {
        match[0]: heading
        for heading in rows[0]
        if (plain := _plain(heading)).startswith(start)
        and (match := _YEAR.search(plain))
    }


def _figures(
    rows: list[dict[str, Any]], sheet: str, year: str
) -> list[tuple[str, str, float | None, float | None]]:
    """Read one year of a table: each council's code, name, count and share.

    DWP gives a share as a fraction, such as 0.272. It becomes a percentage,
    27.2, as every share in the package is.
    """
    headings = {_plain(heading): heading for heading in rows[0]}
    for heading in (NAME, CODE):
        if heading not in headings:
            raise ValueError(_changed(f"table {sheet} has no column '{heading}'"))
    columns = []
    for start in (COUNT, SHARE):
        found = _by_year(rows, start)
        if year not in found:
            raise ValueError(_changed(f"table {sheet} has no column '{start} {year}'"))
        columns.append(found[year])
    name, code, (count, share) = headings[NAME], headings[CODE], columns
    councils = [
        (
            _text(row[code]),
            _text(row[name]).split(WELSH_NAME)[0].strip(),
            number_or_none(row[count]),
            _percent(number_or_none(row[share])),
        )
        for row in rows
        if _text(row[code]).startswith(COUNCILS)
    ]
    if not councils:
        raise ValueError(_changed(f"table {sheet} lists no council"))
    return councils


def _plain(heading: str) -> str:
    """A heading without its line breaks and its marks, such as "[note 2]"."""
    return " ".join(_MARK.sub("", heading).split())


def _text(value: Any) -> str:
    """A cell as text, stripped, with an empty cell as blank text."""
    return "" if value is None else str(value).strip()


def _percent(fraction: float | None) -> float | None:
    """A fraction as a percentage, from 0 to 100, or None where it is missing."""
    # Rounded far below DWP's precision, to leave out float noise such as
    # 27.200000000000003.
    return None if fraction is None else round(100 * fraction, 10)


def _changed(what: str) -> str:
    """Say that DWP's statistics have changed, and what was found."""
    return (
        "DWP's children in low income families statistics could not be read: "
        f"{what}. They may have moved or changed."
    )
