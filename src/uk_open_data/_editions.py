"""Notice when a dataset the package pins to one edition has a newer one.

Each watch asks the publisher's own list which edition is the newest and
compares it with the one the package pins. "Noticing newer editions" in
DEVELOPERS.md says how it is run and what to do with what it finds.
"""

from __future__ import annotations

import calendar
import re
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from functools import partial
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import requests

from uk_open_data import _govuk, _http
from uk_open_data.areas import local_authorities
from uk_open_data.connectivity.api import CONNECTIVITY_2025_URL, CONNECTIVITY_PAGE
from uk_open_data.fuel_poverty.api import RELEASE_PAGE
from uk_open_data.geo.api import _ask
from uk_open_data.imd.api import ENGLAND_IMD_2025_URL
from uk_open_data.postcodes.offline import PUBLISHED_TABLE, SOURCE_NAME, _kept_rows

# The Open Geography Portal's search, and the account ONS publishes from.
PORTAL_SEARCH = "https://www.arcgis.com/sharing/rest/search"
PORTAL_ITEMS = "https://www.arcgis.com/sharing/rest/content/items"
PORTAL_ITEM_PAGE = "https://www.arcgis.com/home/item.html?id="
ONS_ACCOUNT = "ONSGeography_data"
# The postcode lookup's title puts its edition in brackets before this, as a
# month in full and a year, such as "(November 2026)".
_LOOKUP_END = " Lookup in the UK"
# How a person moves the package to a newer edition of the lookup.
POSTCODE_REFRESH = (
    f"{_http.HOME}/blob/main/DEVELOPERS.md#how-is-the-postcode-table-refreshed"
)
_LOOKUP_STEM = SOURCE_NAME.removesuffix(_LOOKUP_END)
_LOOKUP_TITLE = re.compile(
    rf"{re.escape(_LOOKUP_STEM)} \((?P<edition>(?:{'|'.join(calendar.month_name[1:])})"
    rf" \d{{4}})\){re.escape(_LOOKUP_END)}"
)
GOVUK = "https://www.gov.uk"
GOVUK_SEARCH = f"{GOVUK}/api/search.json"
_FUEL_POVERTY_DATA = re.compile(
    r"Sub-regional fuel poverty data (?P<year>\d{4}) \((?P<data>\d{4}) data\)"
)
ENGLISH_INDEX_COLLECTION = (
    f"{GOVUK}/government/collections/english-indices-of-deprivation"
)
ENGLISH_INDEX_2025_PAGE = (
    f"{GOVUK}/government/statistics/english-indices-of-deprivation-2025"
)
_ENGLISH_INDEX = re.compile(r"English indices of deprivation (?P<year>\d{4})")
# The file the package reads from the English index.
_FILE_7 = "File 7"
# The suffixes of a data file attached to a gov.uk page.
_DATA_FILES = (".ods", ".xlsx", ".csv")
WALES_INDEX_PAGE = "https://www.gov.wales/welsh-index-multiple-deprivation"
SCOTLAND_INDEX_SEARCH = (
    "https://www.gov.scot/search/?q=Scottish+Index+of+Multiple+Deprivation"
    "&cat=filter&type=publications"
)
NORTHERN_IRELAND_INDEX_PAGE = "https://www.nisra.gov.uk/statistics/deprivation"


@dataclass(frozen=True)
class Newer:
    """A newer edition of a dataset than the one the package pins.

    Attributes:
        dataset: The dataset's id, as :func:`list_datasets` gives it.
        pinned: The edition the package reads, such as "November 2026".
        found: The newer edition, such as "February 2027".
        url: Where the newer edition is.
        change: What a person changes to move to it.
        note: Anything else to know before moving, such as new council codes.
    """

    dataset: str
    pinned: str
    found: str
    url: str
    change: str
    note: str = ""


def newer_editions() -> tuple[list[Newer], dict[str, str]]:
    """Ask each publisher for its newest edition of each pinned dataset.

    Returns:
        The newer editions found, and for each dataset that could not be
        checked, why. A watch that fails is reported, and the others still run.
    """
    newer: list[Newer] = []
    unchecked: dict[str, str] = {}
    for dataset, watch in WATCHES.items():
        try:
            found = watch(dataset)
        except Exception as error:  # Any failure is reported, never raised.
            unchecked[dataset] = _why(error)
            continue
        if found is not None:
            newer.append(found)
    return newer, unchecked


def report(newer: list[Newer], unchecked: dict[str, str]) -> str:
    """Write what :func:`newer_editions` found as the body of an issue.

    Returns:
        Markdown, or an empty string when every dataset was checked and is on
        its newest edition.
    """
    if not newer and not unchecked:
        return ""
    lines = [
        "The weekly check of the datasets the package pins to one edition "
        "found the following. Moving to a new edition is a person's job, "
        "because a publisher can change its layout: see DEVELOPERS.md.",
    ]
    if newer:
        lines += [
            "",
            "## Newer editions",
            "",
            "| Dataset | Pinned | Newer | What to change | Note |",
            "|---|---|---|---|---|",
            *(
                f"| `{edition.dataset}` | {edition.pinned} | "
                f"[{edition.found}]({edition.url}) | {edition.change} | "
                f"{edition.note} |"
                for edition in newer
            ),
        ]
    if unchecked:
        lines += [
            "",
            "## Not checked",
            "",
            *(f"- `{dataset}`: {why}" for dataset, why in unchecked.items()),
        ]
    return "\n".join(lines) + "\n"


def main() -> None:
    """Write the report of newer editions, empty when there are none."""
    sys.stdout.write(report(*newer_editions()))


def _why(error: Exception) -> str:
    """Why a watch failed, in words that stay the same from week to week.

    A publisher that cannot be reached is named by the kind of failure and the
    status it answered, not by the error's message, which can hold an address
    in memory that changes every run. The issue is only updated when what is
    found changes, so its words must not.
    """
    if isinstance(error, requests.RequestException):
        status = _http.status(error)
        answer = f"answered {status}" if status else "could not be reached"
        return f"{type(error).__name__}: the publisher {answer}"
    return " ".join(f"{type(error).__name__}: {error}".split())


def _pinned_year(dataset: str) -> int:
    """The year of the edition a dataset's id names, such as 2025 for wimd-2025."""
    return int(dataset.rsplit("-", 1)[1])


# --- the postcode lookup ---------------------------------------------------


def _postcode_lookup(dataset: str) -> Newer | None:
    """The newest edition of ONS's postcode lookup, when it is newer.

    It is found on the Open Geography Portal by the title the package knows,
    :data:`SOURCE_NAME`, with the edition in brackets.

    Raises:
        ValueError: If the portal lists no edition under that title, which
            probably means ONS has renamed the lookup.
    """
    if PUBLISHED_TABLE is None:
        msg = "The package pins no postcode table (PUBLISHED_TABLE is None)."
        raise ValueError(msg)
    pinned = PUBLISHED_TABLE["edition"]
    answer = _ask(
        PORTAL_SEARCH,
        {
            "q": f'title:"{_LOOKUP_STEM}" AND owner:{ONS_ACCOUNT}',
            "sortField": "created",
            "sortOrder": "desc",
            "num": 100,
            "f": "json",
        },
    )
    # Each edition's item on the portal, by the edition's name. The portal
    # lists the newest first, so an edition published twice, as a correction,
    # is the item it lists first.
    items: dict[str, str] = {}
    for result in answer.get("results") or []:
        if match := _LOOKUP_TITLE.fullmatch(str(result.get("title") or "")):
            items.setdefault(match["edition"], str(result.get("id")))
    if not items:
        msg = (
            f"The Open Geography Portal lists no edition of '{SOURCE_NAME}'. ONS "
            "may have renamed the lookup: find its new title and change "
            "SOURCE_NAME in postcodes/offline.py."
        )
        raise ValueError(msg)
    found = max(items, key=_month)
    if _month(found) <= _month(pinned):
        return None
    return Newer(
        dataset=dataset,
        pinned=pinned,
        found=found,
        url=f"{PORTAL_ITEM_PAGE}{items[found]}",
        change=(
            f"The steps in [How is the postcode table refreshed?]({POSTCODE_REFRESH})"
        ),
        note=_council_codes_note(items[found]),
    )


def _council_codes_note(item: str) -> str:
    """What a newer edition's council codes mean for moving to it.

    New codes mean councils were reorganised. A failure to read them is said,
    and the newer edition is still reported.
    """
    try:
        new_codes = _new_council_codes(item)
    except Exception as error:  # The edition is newer whatever its codes are.
        return (
            f"Its council codes could not be checked ({_why(error)}), so check "
            "them before moving to it."
        )
    if not new_codes:
        return "Every council code in it is one the package knows."
    return (
        f"New council codes: {', '.join(new_codes)}. Councils were reorganised, "
        "so moving to this edition also moves CODES_YEAR, the maps' outlines and "
        "the workspace: a release of its own."
    )


def _month(edition: str) -> date:
    """The month an edition such as "November 2026" names."""
    return datetime.strptime(edition, "%B %Y").date()


def _new_council_codes(item: str) -> list[str]:
    """The English and Welsh council codes in an edition the package doesn't know.

    The edition's file is downloaded and read as the table is built from it,
    so only the councils of the postcodes the table keeps count.

    Raises:
        ValueError: If no postcode in the file is placed in England or Wales,
            so there are no codes to check, not merely no new ones.
    """
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "lookup.zip"
        source.write_bytes(_http.get(f"{PORTAL_ITEMS}/{item}/data").content)
        codes = {council for _, _, council in _kept_rows(source)}
    if not codes:
        msg = "The lookup places no postcode in England or Wales."
        raise ValueError(msg)
    return sorted(codes - local_authorities().keys())


# --- gov.uk ----------------------------------------------------------------


def _fuel_poverty(dataset: str) -> Newer | None:
    """The newest sub-regional fuel poverty data on gov.uk, when it is newer.

    gov.uk's search is asked, not DESNZ's collection, which does not always
    list the latest release.

    Raises:
        ValueError: If the search finds no sub-regional fuel poverty data, or
            not the pinned release, so its years cannot be compared.
    """
    answer = _http.get(
        GOVUK_SEARCH,
        params={
            "q": '"Sub-regional fuel poverty data"',
            "order": "-public_timestamp",
            "count": 20,
            "fields": "title,link",
        },
    ).json()
    releases = _titled(answer.get("results") or [], _FUEL_POVERTY_DATA, "link")
    if not releases:
        msg = "gov.uk's search finds no sub-regional fuel poverty data."
        raise ValueError(msg)
    pinned = next((match for match, url in releases if url == RELEASE_PAGE), None)
    if pinned is None:
        msg = (
            f"gov.uk's search does not list the pinned release, {RELEASE_PAGE}. "
            "If it has moved, change RELEASE_PAGE in fuel_poverty/api.py."
        )
        raise ValueError(msg)
    newest, url = max(releases, key=lambda release: _release_years(release[0]))
    if _release_years(newest) <= _release_years(pinned):
        return None
    return Newer(
        dataset=dataset,
        pinned=pinned[0],
        found=newest[0],
        url=url,
        change="`RELEASE_PAGE` in fuel_poverty/api.py",
    )


def _release_years(release: re.Match[str]) -> tuple[int, int]:
    """A fuel poverty release's year and its data's year, which order releases."""
    return int(release["year"]), int(release["data"])


def _connectivity(dataset: str) -> Newer | None:
    """The latest edition on DfT's connectivity page, or the pinned file's successor.

    An edition is a data file whose title names its year. The latest is the one
    naming the greatest year, wherever the page lists it. Other files of the
    pinned edition, such as the same data as CSV, are not newer, and a file whose
    title names no year, such as a data dictionary, is no edition. If the pinned
    file has gone and nothing later is attached, a file of its edition replaces
    it, perhaps revised.

    Raises:
        ValueError: If the page has no data file attached, or the pinned file
            has gone and no file names its edition or a later one.
    """
    files = _data_files(CONNECTIVITY_PAGE)
    pinned_year = _pinned_year(dataset)
    pinned_there = any(url == CONNECTIVITY_2025_URL for _, url in files)
    # The first file the page lists of the latest edition.
    found, url = max(files, key=lambda file: _year_named(file[0]))
    year = _year_named(found)
    if pinned_there and year <= pinned_year:
        return None
    if year < pinned_year:
        msg = (
            f"{CONNECTIVITY_PAGE} no longer has the pinned file, and no file "
            "there names its edition or a later one. Find the file DfT now "
            "publishes and change CONNECTIVITY_2025_URL in connectivity/api.py."
        )
        raise ValueError(msg)
    return Newer(
        dataset=dataset,
        pinned=CONNECTIVITY_2025_URL.rsplit("/", 1)[-1],
        found=found,
        url=url,
        change="`CONNECTIVITY_2025_URL` in connectivity/api.py",
    )


def _year_named(title: str) -> int:
    """The latest year a title names, or 0 when it names none."""
    return max(map(int, re.findall(r"\d{4}", title)), default=0)


def _english_index(dataset: str) -> Newer | None:
    """A newer English index of deprivation, or a revised File 7 of the 2025 one.

    Raises:
        ValueError: If the collection lists no index, or the 2025 page has no
            File 7.
    """
    collection = _govuk.page(ENGLISH_INDEX_COLLECTION)
    indices = {
        int(match["year"]): url
        for match, url in _titled(
            _govuk.listed(collection, "links", "documents"),
            _ENGLISH_INDEX,
            "base_path",
        )
    }
    if not indices:
        msg = f"{ENGLISH_INDEX_COLLECTION} lists no English indices of deprivation."
        raise ValueError(msg)
    newest = max(indices)
    pinned_year = _pinned_year(dataset)
    if newest > pinned_year:
        return Newer(
            dataset=dataset,
            pinned=f"English indices of deprivation {pinned_year}",
            found=f"English indices of deprivation {newest}",
            url=indices[newest],
            change="`ENGLAND_IMD_2025_URL` and the 2025 index in imd/api.py",
        )
    file_7 = [
        url
        for title, url in _data_files(ENGLISH_INDEX_2025_PAGE)
        if title.startswith(_FILE_7)
    ]
    if not file_7:
        msg = f"{ENGLISH_INDEX_2025_PAGE} has no {_FILE_7} attached."
        raise ValueError(msg)
    # File 7 can be attached in more than one format: only its loss is news.
    if ENGLAND_IMD_2025_URL in file_7:
        return None
    return Newer(
        dataset=dataset,
        pinned=f"{pinned_year}, {_FILE_7} as the package reads it",
        found=f"{pinned_year}, {_FILE_7} revised",
        url=file_7[0],
        change="`ENGLAND_IMD_2025_URL` in imd/api.py",
    )


def _titled(
    entries: list[Any], title: re.Pattern[str], path: str
) -> list[tuple[re.Match[str], str]]:
    """The gov.uk entries whose whole title matches, each with its address.

    Args:
        entries: A collection's documents or the search's results.
        title: The pattern a title must match in full.
        path: The key of an entry's path on gov.uk.
    """
    return [
        (match, urljoin(GOVUK, str(entry.get(path) or "")))
        for entry in entries
        if isinstance(entry, dict)
        and (match := title.fullmatch(str(entry.get("title") or "")))
    ]


def _data_files(page: str) -> list[tuple[str, str]]:
    """The title and address of each data file attached to a gov.uk page.

    Raises:
        ValueError: If the page has none.
    """
    files = [
        (str(attachment.get("title") or url), url)
        for attachment in _govuk.attachments(_govuk.page(page))
        if (url := str(attachment.get("url") or "")).lower().endswith(_DATA_FILES)
    ]
    if not files:
        msg = f"{page} has no data file attached."
        raise ValueError(msg)
    return files


# --- indices published every few years -------------------------------------


def _year_on_page(page: str, edition: str, change: str, dataset: str) -> Newer | None:
    """The latest edition a publisher's page names, when it is newer.

    Only an edition named as a whole title counts, such as a link reading
    "Welsh Index of Multiple Deprivation 2025", perhaps with a short code in
    brackets after it. A later year mentioned in a sentence, or in the title
    of a consultation or an update about the next edition, is not an edition.

    Args:
        page: The publisher's page that names its editions.
        edition: An edition's name with "{year}" for its year, such as "Welsh
            Index of Multiple Deprivation {year}".
        change: What a person changes to move to a newer edition.
        dataset: The dataset's id, which ends in the year of its edition, such
            as "wimd-2025".

    Raises:
        ValueError: If the page names no edition.
    """
    name = re.escape(edition).replace(re.escape("{year}"), r"(\d{4})")
    title = rf">\s*{name}(?:\s*\([A-Za-z0-9]+\))?\s*<"
    text = _http.get(page).text
    years = [int(year) for year in re.findall(title, text, re.IGNORECASE)]
    if not years:
        msg = f"{page} names no edition: '{edition.format(year='YYYY')}'."
        raise ValueError(msg)
    pinned = _pinned_year(dataset)
    newest = max(years)
    if newest <= pinned:
        return None
    return Newer(
        dataset=dataset,
        pinned=edition.format(year=pinned),
        found=edition.format(year=newest),
        url=page,
        change=change,
    )


# One watch for each pinned dataset, by its id, which each is given.
WATCHES: dict[str, Callable[[str], Newer | None]] = {
    "ons-postcode-lookup": _postcode_lookup,
    "desnz-fuel-poverty": _fuel_poverty,
    "dft-connectivity-2025": _connectivity,
    "iod-2025": _english_index,
    "wimd-2025": partial(
        _year_on_page,
        WALES_INDEX_PAGE,
        "Welsh Index of Multiple Deprivation {year}",
        "`WALES_WIMD_2025_DATASET` in imd/api.py",
    ),
    "simd-2020": partial(
        _year_on_page,
        SCOTLAND_INDEX_SEARCH,
        "Scottish Index of Multiple Deprivation {year}",
        "`SCOTLAND_SIMD_2020_URL` in imd/api.py",
    ),
    "nimdm-2017": partial(
        _year_on_page,
        NORTHERN_IRELAND_INDEX_PAGE,
        "Northern Ireland Multiple Deprivation Measure {year}",
        "`NI_NIMDM_2017_URL` in imd/api.py",
    ),
}


if __name__ == "__main__":
    main()
