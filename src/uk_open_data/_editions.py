"""Notice when a dataset the package pins to one edition has a newer one.

Most loaders find the newest edition themselves. These read one edition,
because a publisher's next edition can change its layout, so moving to it is a
person's job. Each watch here asks the publisher's own list which edition is
the newest and compares it with the one the package pins.

A weekly job (``.github/workflows/editions.yml``) runs this and keeps one
issue up to date with what it finds:

    uv run python -m uk_open_data._editions
"""

from __future__ import annotations

import re
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from functools import partial
from pathlib import Path
from urllib.parse import urljoin

from uk_open_data import _govuk, _http
from uk_open_data.areas import local_authorities
from uk_open_data.connectivity.api import CONNECTIVITY_2025_URL, CONNECTIVITY_PAGE
from uk_open_data.fuel_poverty.api import RELEASE_PAGE
from uk_open_data.imd.api import ENGLAND_IMD_2025_URL
from uk_open_data.postcodes.offline import (
    PUBLISHED_TABLE,
    SOURCE_NAME,
    _source_rows,
)

# The Open Geography Portal's search, and the account ONS publishes from.
PORTAL_SEARCH = "https://www.arcgis.com/sharing/rest/search"
PORTAL_ITEMS = "https://www.arcgis.com/sharing/rest/content/items"
PORTAL_ITEM_PAGE = "https://www.arcgis.com/home/item.html?id="
ONS_ACCOUNT = "ONSGeography_data"
# The postcode lookup's title puts its edition in brackets before this.
_LOOKUP_END = " Lookup in the UK"
GOVUK = "https://www.gov.uk"
FUEL_POVERTY_COLLECTION = f"{GOVUK}/government/collections/fuel-poverty-statistics"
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
            found = watch()
        except Exception as error:  # Any failure is reported, never raised.
            unchecked[dataset] = " ".join(f"{type(error).__name__}: {error}".split())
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


# --- the postcode lookup ---------------------------------------------------


def _postcode_lookup() -> Newer | None:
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
    stem = SOURCE_NAME.removesuffix(_LOOKUP_END)
    title = re.compile(
        rf"{re.escape(stem)} \((?P<edition>[A-Z][a-z]+ \d{{4}})\)"
        rf"{re.escape(_LOOKUP_END)}"
    )
    answer = _http.get(
        PORTAL_SEARCH,
        params={
            "q": f'title:"{stem}" AND owner:{ONS_ACCOUNT}',
            "sortField": "created",
            "sortOrder": "desc",
            "num": 100,
            "f": "json",
        },
    ).json()
    editions = {
        _month(match["edition"]): (match["edition"], str(item.get("id")))
        for item in answer.get("results") or []
        if (match := title.fullmatch(str(item.get("title") or "")))
    }
    if not editions:
        msg = (
            f"The Open Geography Portal lists no edition of '{SOURCE_NAME}'. ONS "
            "may have renamed the lookup: find its new title and change "
            "SOURCE_NAME in postcodes/offline.py."
        )
        raise ValueError(msg)
    newest = max(editions)
    if newest <= _month(pinned):
        return None
    found, item = editions[newest]
    new_codes = _new_council_codes(item)
    note = ""
    if new_codes:
        note = (
            f"New council codes: {', '.join(new_codes)}. Councils were "
            "reorganised, so moving to this edition also moves CODES_YEAR, the "
            "maps' outlines and the workspace: a release of its own."
        )
    return Newer(
        dataset="ons-postcode-lookup",
        pinned=pinned,
        found=found,
        url=f"{PORTAL_ITEM_PAGE}{item}",
        change="Build a postcode table from it, and pin it in `PUBLISHED_TABLE` "
        "in postcodes/offline.py",
        note=note,
    )


def _month(edition: str) -> date:
    """The month an edition such as "November 2026" names."""
    return datetime.strptime(edition, "%B %Y").date()


def _new_council_codes(item: str) -> list[str]:
    """The English and Welsh council codes in an edition the package doesn't know.

    The edition's file is downloaded and read as the table is built from it.
    """
    content = _http.get(f"{PORTAL_ITEMS}/{item}/data").content
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "lookup.zip"
        source.write_bytes(content)
        codes = {
            code
            for row in _source_rows(source)
            if (code := row["ladcd"].strip()).startswith(("E", "W"))
        }
    return sorted(codes - local_authorities().keys())


# --- gov.uk ----------------------------------------------------------------


def _fuel_poverty() -> Newer | None:
    """The newest sub-regional fuel poverty data on gov.uk, when it is newer.

    Raises:
        ValueError: If the collection lists no sub-regional fuel poverty data.
    """
    collection = _govuk.page(FUEL_POVERTY_COLLECTION)
    releases = {
        (int(match["year"]), int(match["data"])): (
            str(document.get("title")),
            urljoin(GOVUK, str(document.get("base_path") or "")),
        )
        for document in _govuk.listed(collection, "links", "documents")
        if isinstance(document, dict)
        and (match := _FUEL_POVERTY_DATA.fullmatch(str(document.get("title") or "")))
    }
    if not releases:
        msg = f"{FUEL_POVERTY_COLLECTION} lists no sub-regional fuel poverty data."
        raise ValueError(msg)
    found, url = releases[max(releases)]
    if url == RELEASE_PAGE:
        return None
    pinned = next(
        (title for title, page in releases.values() if page == RELEASE_PAGE),
        RELEASE_PAGE,
    )
    return Newer(
        dataset="desnz-fuel-poverty",
        pinned=pinned,
        found=found,
        url=url,
        change="`RELEASE_PAGE` in fuel_poverty/api.py",
    )


def _connectivity() -> Newer | None:
    """A data file on DfT's connectivity page other than the one the package reads.

    Raises:
        ValueError: If the page has no data file attached.
    """
    files = _data_files(CONNECTIVITY_PAGE)
    others = {
        title: url for title, url in files.items() if url != CONNECTIVITY_2025_URL
    }
    if not others and CONNECTIVITY_2025_URL in files.values():
        return None
    found, url = next(iter(others.items()))
    return Newer(
        dataset="dft-connectivity-2025",
        pinned=CONNECTIVITY_2025_URL.rsplit("/", 1)[-1],
        found=found,
        url=url,
        change="`CONNECTIVITY_2025_URL` in connectivity/api.py",
    )


def _english_index() -> Newer | None:
    """A newer English index of deprivation, or a revised File 7 of the 2025 one.

    Raises:
        ValueError: If the collection lists no index, or the 2025 page has no
            File 7.
    """
    collection = _govuk.page(ENGLISH_INDEX_COLLECTION)
    indices = {
        int(match["year"]): urljoin(GOVUK, str(document.get("base_path") or ""))
        for document in _govuk.listed(collection, "links", "documents")
        if isinstance(document, dict)
        and (match := _ENGLISH_INDEX.fullmatch(str(document.get("title") or "")))
    }
    if not indices:
        msg = f"{ENGLISH_INDEX_COLLECTION} lists no English indices of deprivation."
        raise ValueError(msg)
    newest = max(indices)
    if newest > 2025:
        return Newer(
            dataset="iod-2025",
            pinned="English indices of deprivation 2025",
            found=f"English indices of deprivation {newest}",
            url=indices[newest],
            change="`ENGLAND_IMD_2025_URL` and the 2025 index in imd/api.py",
        )
    file_7 = [
        url
        for title, url in _data_files(ENGLISH_INDEX_2025_PAGE).items()
        if title.startswith(_FILE_7)
    ]
    if not file_7:
        msg = f"{ENGLISH_INDEX_2025_PAGE} has no {_FILE_7} attached."
        raise ValueError(msg)
    if file_7[0] == ENGLAND_IMD_2025_URL:
        return None
    return Newer(
        dataset="iod-2025",
        pinned=f"2025, {_FILE_7} as the package reads it",
        found=f"2025, {_FILE_7} revised",
        url=file_7[0],
        change="`ENGLAND_IMD_2025_URL` in imd/api.py",
    )


def _data_files(page: str) -> dict[str, str]:
    """The data files attached to a gov.uk page, by title.

    Raises:
        ValueError: If the page has none.
    """
    files = {
        str(attachment.get("title") or url): url
        for attachment in _govuk.attachments(_govuk.page(page))
        if (url := str(attachment.get("url") or "")).lower().endswith(_DATA_FILES)
    }
    if not files:
        msg = f"{page} has no data file attached."
        raise ValueError(msg)
    return files


# --- indices published every few years -------------------------------------


def _year_on_page(dataset: str, page: str, edition: str, change: str) -> Newer | None:
    """The latest edition a publisher's page names, when it is newer.

    Args:
        dataset: The dataset's id, which ends in the year of its edition, such
            as "wimd-2025".
        page: The publisher's page that names its editions.
        edition: An edition's name with "{year}" for its year, such as "Welsh
            Index of Multiple Deprivation {year}".
        change: What a person changes to move to a newer edition.

    Raises:
        ValueError: If the page names no edition.
    """
    pattern = re.escape(edition).replace(re.escape("{year}"), r"(\d{4})")
    text = _http.get(page).text
    years = [int(year) for year in re.findall(pattern, text, re.IGNORECASE)]
    if not years:
        msg = f"{page} names no edition: '{edition.format(year='YYYY')}'."
        raise ValueError(msg)
    pinned = int(dataset.rsplit("-", 1)[1])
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


# One watch for each pinned dataset, by its id.
WATCHES: dict[str, Callable[[], Newer | None]] = {
    "ons-postcode-lookup": _postcode_lookup,
    "desnz-fuel-poverty": _fuel_poverty,
    "dft-connectivity-2025": _connectivity,
    "iod-2025": _english_index,
    "wimd-2025": partial(
        _year_on_page,
        "wimd-2025",
        WALES_INDEX_PAGE,
        "Welsh Index of Multiple Deprivation {year}",
        "`WALES_WIMD_2025_DATASET` in imd/api.py",
    ),
    "simd-2020": partial(
        _year_on_page,
        "simd-2020",
        SCOTLAND_INDEX_SEARCH,
        "Scottish Index of Multiple Deprivation {year}",
        "`SCOTLAND_SIMD_2020_URL` in imd/api.py",
    ),
    "nimdm-2017": partial(
        _year_on_page,
        "nimdm-2017",
        NORTHERN_IRELAND_INDEX_PAGE,
        "Northern Ireland Multiple Deprivation Measure {year}",
        "`NI_NIMDM_2017_URL` in imd/api.py",
    ),
}


if __name__ == "__main__":
    main()
