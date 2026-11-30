"""
Build the shipped table of council codes: today's, and the ones before them.

Reads today's councils from ONS's newest list of local authority names and
codes, and the changes to council codes from ONS's Code History Database.
Run it when ONS publishes new council codes; the weekly check of the public
sources says when. A new edition of the Code History Database is needed for
new changes: when ONS publishes one, change ``CHD_ITEM`` and ``CHD_EDITION``
below first.

Usage:
    uv run python -m uk_open_data.areas._ingestion
"""

import csv
import io
import json
import logging
import time
import zipfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from uk_open_data import _http
from uk_open_data.areas.api import FILE_FORMAT, follow
from uk_open_data.geo._enums import Month
from uk_open_data.geo._ingestion import ARCGIS_BASE_URL, _fetch_services, _parse_service
from uk_open_data.geo.api import _ask

logger = logging.getLogger(__name__)

# The Code History Database, June 2026 edition. A new edition has a new item:
# find it on the Open Geography Portal and change these.
CHD_EDITION = "June 2026"
CHD_ITEM = "e0bc41722b1a4b76a6ecfff14f91cbb4"
CHD_URL = f"https://www.arcgis.com/sharing/rest/content/items/{CHD_ITEM}/data"
CHD_PAGE = f"https://geoportal.statistics.gov.uk/datasets/{CHD_ITEM}"
# The entities that are councils: unitary authorities, districts, metropolitan
# districts and London boroughs in England, and the councils of Wales,
# Scotland and Northern Ireland.
COUNCILS = ("E06", "E07", "E08", "E09", "W06", "S12", "N09")
MONTHS = tuple(month.name for month in Month)
OUTPUT = Path(__file__).parent / "data" / "council_codes.json"
PAGE = 2000
# More pages than any list of councils needs: a service that keeps answering
# is stopped here rather than read for ever.
MAX_PAGES = 50
# The catalogue of services sometimes answers with nothing when it is busy.
CATALOGUE_TRIES = 3
CATALOGUE_WAIT_SECONDS = 5


def build_table() -> dict[str, Any]:
    """Build the table of today's councils and every change to their codes.

    Raises:
        ValueError: If a source cannot be read, or a change cannot be settled.
    """
    service, year = newest_council_list()
    councils = _todays_councils(service, year)
    changes = [
        change
        for change in _changes(_chd_rows(CHD_URL))
        # A council that gave land away but kept its code is not retired.
        if change[0] not in councils
    ]
    _check_chains(changes, councils)
    return {
        "format": FILE_FORMAT,
        "note": (
            f"Code History Database, {CHD_EDITION}, and local authority names "
            f"and codes ({service}), from the Office for National Statistics. "
            "Contains public sector information licensed under the Open "
            "Government Licence v3.0."
        ),
        "year": year,
        "edition": f"{CHD_EDITION}, with the local authority codes of {year}",
        "page": CHD_PAGE,
        "councils": dict(sorted(councils.items())),
        "changes": changes,
    }


def newest_council_list() -> tuple[str, int]:
    """Find ONS's newest list of local authority names and codes for the UK.

    Returns:
        The list's service name and the year of its codes.

    Raises:
        ValueError: If ONS lists none.
    """
    lists = [
        parsed
        for name in _services()
        if (parsed := _parse_service(name))
        and parsed["geography"] == "LAD"
        and parsed["resolution"] == "NC"
        and parsed["region"] == "UK"
    ]
    if not lists:
        msg = "ONS lists no local authority names and codes."
        raise ValueError(msg)
    newest = max(lists, key=_release)
    return newest["arcgis_id"], int(newest["year"])


def newest_council_codes() -> set[str]:
    """Every council code in ONS's newest list of local authority names and codes.

    The weekly check of the public sources compares these with the shipped
    table, to tell when ONS has published new council codes.
    """
    service, year = newest_council_list()
    return set(_todays_councils(service, year))


def code_history_answers() -> bool:
    """Whether the Code History Database is still where the table says it is."""
    url = f"https://www.arcgis.com/sharing/rest/content/items/{CHD_ITEM}"
    item = _http.get(url, params={"f": "json"}).json()
    return "Code History Database" in str(item.get("title", ""))


def _services() -> list[str]:
    """The names of ONS's services, asked again when the catalogue answers empty."""
    for attempt in range(CATALOGUE_TRIES):
        names = _fetch_services()
        if names:
            return names
        if attempt + 1 < CATALOGUE_TRIES:
            time.sleep(CATALOGUE_WAIT_SECONDS)
    return []


def _release(parsed: dict[str, str]) -> tuple[int, int, str]:
    """When a list was released: its year, its month, then its version."""
    month = parsed["month"]
    rank = MONTHS.index(month) if month in MONTHS else -1
    return int(parsed["year"]), rank, parsed["arcgis_id"]


def _todays_councils(service: str, year: int) -> dict[str, str]:
    """Every council's code and name from a names-and-codes list.

    Raises:
        ValueError: If the list holds no council.
    """
    prefix = f"LAD{year % 100}"
    rows = _rows(service, f"{prefix}CD,{prefix}NM")
    councils = {row[f"{prefix}CD"]: row[f"{prefix}NM"] for row in rows}
    if not councils:
        msg = f"{service} lists no council."
        raise ValueError(msg)
    return councils


def _rows(service: str, fields: str) -> list[dict[str, Any]]:
    """Every row of an ONS table, page by page.

    Raises:
        requests.RequestException: If the service answers with an error.
        ValueError: If it sends its first page again, or never stops.
    """
    url = f"{ARCGIS_BASE_URL}/{service}/FeatureServer/0/query"
    rows: list[dict[str, Any]] = []
    for _ in range(MAX_PAGES):
        params = {
            "where": "1=1",
            "outFields": fields,
            "returnGeometry": "false",
            "orderByFields": fields.split(",")[0],
            "resultOffset": len(rows),
            "resultRecordCount": PAGE,
            "f": "json",
        }
        answer = _ask(url, params)
        page = [feature["attributes"] for feature in answer.get("features", [])]
        if rows and page and page[0] == rows[0]:
            msg = f"{service} sent its first page again."
            raise ValueError(msg)
        rows.extend(page)
        if not page or not answer.get("exceededTransferLimit"):
            return rows
    msg = f"{service} sent more than {MAX_PAGES} pages."
    raise ValueError(msg)


def _chd_rows(url: str) -> list[dict[str, str]]:
    """The rows of Changes.csv in the Code History Database."""
    content = _http.get(url, timeout=300).content
    with (
        zipfile.ZipFile(io.BytesIO(content)) as archive,
        archive.open("Changes.csv") as file,
    ):
        # The file is not UTF-8: Welsh names use Latin-1 characters.
        return list(csv.DictReader(io.TextIOWrapper(file, encoding="latin-1")))


def _changes(rows: list[dict[str, str]]) -> list[list[str]]:
    """One change for each council code the database retires, with its successor.

    A council whose land went to more than one successor, such as Barnsley in
    2025, goes whole to the successor of the same name.

    Raises:
        ValueError: If a code has more than one successor and none of its name.
    """
    successors: dict[str, set[tuple[str, str, str, str]]] = defaultdict(set)
    for row in rows:
        old, new = row["GEOGCD_P"], row["GEOGCD"]
        if old[:3] in COUNCILS and new[:3] in COUNCILS and old != new:
            date = datetime.strptime(row["OPER_DATE"][:10], "%d/%m/%Y").date()
            successors[old].add((row["GEOGNM_P"], new, row["GEOGNM"], date.isoformat()))
    return [
        [old, *_successor(old, options)] for old, options in sorted(successors.items())
    ]


def _successor(
    old: str, options: set[tuple[str, str, str, str]]
) -> tuple[str, str, str, str]:
    """The successor of a retired code: its only one, or the one of its name."""
    if len(options) == 1:
        return next(iter(options))
    named = [option for option in options if option[0] == option[2]]
    if len(named) != 1:
        msg = f"{old} has {len(options)} successors and none clearly its own."
        raise ValueError(msg)
    return named[0]


def _check_chains(changes: list[list[str]], councils: dict[str, str]) -> None:
    """Check that every retired code leads to one of today's councils.

    Raises:
        ValueError: If a chain of changes ends at a code no council has today.
    """
    successor = {change[0]: change[2] for change in changes}
    for old in successor:
        code = follow(successor, old)
        if code not in councils:
            msg = f"{old} leads to {code}, which no council has today."
            raise ValueError(msg)


def main() -> None:
    """Build the table and write it beside the package's code."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    table = build_table()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(table, indent=1) + "\n", encoding="utf-8")
    logger.info(
        "Wrote %s: %d councils, %d changes.",
        OUTPUT,
        len(table["councils"]),
        len(table["changes"]),
    )


if __name__ == "__main__":
    main()
