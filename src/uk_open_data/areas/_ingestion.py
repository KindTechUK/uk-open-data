"""
Build the shipped tables of council codes, and of the areas councils are in.

Reads today's councils from ONS's newest list of local authority names and
codes, and the changes to council codes from ONS's Code History Database.
Then reads ONS's lookups from those councils to counties, community safety
partnerships, police force areas, regions and combined authorities, with the
2021 Census residents that weight them.

Run it when ONS publishes new council codes or lookups; the weekly check of
the public sources says when. A new edition of the Code History Database is
needed for new changes: when ONS publishes one, change ``CHD_ITEM`` and
``CHD_EDITION`` below first.

Usage:
    uv run python -m uk_open_data.areas._ingestion
"""

import csv
import io
import json
import logging
import re
import time
import zipfile
from collections import Counter, defaultdict
from collections.abc import Mapping
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from typing import Any, NamedTuple

import narwhals.stable.v2 as nw

from uk_open_data import _http
from uk_open_data._mapping import (
    geo_code_field,
    geo_name_field,
    resolve_nomis_geography,
)
from uk_open_data._nations import nations_label
from uk_open_data.areas.api import (
    AREA_KINDS,
    FILE_FORMAT,
    LOOKUPS_FORMAT,
    bring_forward,
    follow,
)
from uk_open_data.geo._enums import Month
from uk_open_data.geo._ingestion import ARCGIS_BASE_URL, _fetch_services, _parse_service
from uk_open_data.geo.api import _ask
from uk_open_data.ons import load_ons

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
LOOKUPS_OUTPUT = Path(__file__).parent / "data" / "lookups.json"
# The lookups cover the councils of England and Wales, by their codes' letters.
ENGLAND_AND_WALES = ("E", "W")


class Lookup(NamedTuple):
    """An ONS lookup from councils to one kind of area.

    Attributes:
        service: The start of its service's name. LAD{yy} is the year of the
            council codes.
        letters: The letters of the area's fields in it.
        nations: The letters of the nations whose councils it holds.
        every: Whether it holds every council of those nations, or only those
            in an area, as most English councils are in no combined authority.
        names_only: Whether it is read only for the areas' names and councils.
            Such a lookup is read at its own newest year, up to the others'.
            The others share figures among councils, so are read at the newest
            year they have in common with the neighbourhoods that split a
            council.
    """

    service: str
    letters: str
    nations: tuple[str, ...] = ENGLAND_AND_WALES
    every: bool = True
    names_only: bool = False


LOOKUPS = {
    "county": Lookup("LAD{yy}_CTYUA{yy}_EW_LU", "CTYUA"),
    "community_safety_partnership": Lookup("LAD{yy}_CSP{yy}_PFA{yy}_EW_LU", "CSP"),
    "police_force_area": Lookup("LAD{yy}_CSP{yy}_PFA{yy}_EW_LU", "PFA"),
    "combined_authority": Lookup(
        "LAD{yy}_CAUTH{yy}_EN_LU", "CAUTH", ("E",), every=False, names_only=True
    ),
    "region": Lookup("LAD{yy}_RGN{yy}_EN_LU", "RGN", ("E",), names_only=True),
}
# The 2021 neighbourhoods each council holds. Their centres, and the outlines
# of the partnerships, place the neighbourhoods of a council split between them.
NEIGHBOURHOODS = "LSOA21_WD{yy}_LAD{yy}_EW_LU"
NEIGHBOURHOOD_YEAR = 2021
# Usual residents at the 2021 Census (table TS001), from Nomis. Its measure
# 20100 is the count, and type of residence 0 is all usual residents.
CENSUS_RESIDENTS = "NM_2021_1"
PAGE = 2000
# More pages than any list of councils needs: a service that keeps answering
# is stopped here rather than read for ever.
MAX_PAGES = 50
# The catalogue of services sometimes answers with nothing when it is busy.
CATALOGUE_TRIES = 3
CATALOGUE_WAIT_SECONDS = 5


def build_table(services: list[str]) -> dict[str, Any]:
    """Build the table of today's councils and every change to their codes.

    Args:
        services: The names of ONS's services.

    Raises:
        ValueError: If a source cannot be read, or a change cannot be settled.
    """
    service, year = newest_council_list(services)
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


def newest_council_list(services: list[str]) -> tuple[str, int]:
    """Find ONS's newest list of local authority names and codes for the UK.

    Args:
        services: The names of ONS's services.

    Returns:
        The list's service name and the year of its codes.

    Raises:
        ValueError: If ONS lists none.
    """
    newest = _newest_service(services, "LAD", "UK", "NC")
    return newest["arcgis_id"], int(newest["year"])


def newest_council_codes() -> set[str]:
    """Every council code in ONS's newest list of local authority names and codes.

    The weekly check of the public sources compares these with the shipped
    table, to tell when ONS has published new council codes.
    """
    service, year = newest_council_list(_services())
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


def _newest_service(
    services: list[str],
    geography: str,
    region: str,
    resolution: str,
    year: str | None = None,
) -> dict[str, str]:
    """ONS's newest service of one kind, read from its name as geo's catalogue is.

    Args:
        services: The names of ONS's services.
        geography: The kind of area, such as ``"LAD"``.
        region: Where it covers, such as ``"UK"``.
        resolution: Its resolution, such as ``"NC"`` for names and codes.
        year: The year of its areas, or None for the newest.

    Raises:
        ValueError: If ONS lists none.
    """
    kind = (geography, region, resolution)
    found = [
        parsed
        for name in services
        if (parsed := _parse_service(name))
        and (parsed["geography"], parsed["region"], parsed["resolution"]) == kind
        and year in (None, parsed["year"])
    ]
    if not found:
        msg = f"ONS lists no {' '.join(kind)} service{f' of {year}' if year else ''}."
        raise ValueError(msg)
    return max(found, key=_release)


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


def _rows(service: str, fields: str, where: str = "1=1") -> list[dict[str, Any]]:
    """Every row of an ONS table, or those a condition picks, page by page.

    Raises:
        requests.RequestException: If the service answers with an error.
        ValueError: If it sends its first page again, or never stops.
    """
    url = f"{ARCGIS_BASE_URL}/{service}/FeatureServer/0/query"
    rows: list[dict[str, Any]] = []
    for _ in range(MAX_PAGES):
        params = {
            "where": where,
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


def build_lookups(services: list[str], councils: Mapping[str, str]) -> dict[str, Any]:
    """Build the table of the areas each council is in, by kind of area.

    Reads ONS's newest lookups, which must hold today's councils of England
    and Wales, or of England for those that cover only England. Each row is
    the part of a council in an area, with its residents at the 2021 Census:
    the council's published figure, or for a council split between
    partnerships, its share by the residents of its neighbourhoods.

    Args:
        services: The names of ONS's services.
        councils: Today's councils: code to name.

    Raises:
        ValueError: If a source cannot be read, or a lookup does not hold
            today's councils of England and Wales.
    """
    years, rows = _newest_lookups(services)
    wanted = {
        code: name
        for code, name in councils.items()
        if code.startswith(ENGLAND_AND_WALES)
    }
    _check_councils(rows, set(wanted), years)
    residents = _council_residents(set(wanted))
    split = _split_councils(rows["community_safety_partnership"])
    yy = years["community_safety_partnership"]
    parts = _split_residents(services, yy, split, residents)
    # Lookups read only for names may be older, as ONS may not yet have
    # published that year's.
    older = [
        f"the {kind.replace('_', ' ')} lookup of 20{year}"
        for kind, year in years.items()
        if year != yy
    ]
    when = f"of 20{yy}" + (f", except {' and '.join(older)}" if older else "")
    return {
        "format": LOOKUPS_FORMAT,
        "note": (
            "Local authority to county, community safety partnership, police "
            f"force area, combined authority and region lookups {when}, from "
            "the Office for National Statistics, with usual residents from the "
            "2021 Census (TS001), on Nomis. Contains public sector information "
            "licensed under the Open Government Licence v3.0."
        ),
        "edition": f"Lookups {when}, with residents from the 2021 Census",
        "councils": dict(sorted(wanted.items())),
        "lookups": {kind: _lookup(rows[kind], residents, parts) for kind in AREA_KINDS},
    }


def newest_lookups() -> dict[str, set[tuple[str, str, str]]]:
    """Each council, and the code and name of each area it is in, by kind of area.

    Read from ONS's newest lookups, as the table is built. The weekly check of
    the public sources compares these with the shipped table, to tell when ONS
    has published new lookups.
    """
    _, rows = _newest_lookups(_services())
    return {kind: set(found) for kind, found in rows.items()}


def _newest_lookups(
    services: list[str],
) -> tuple[dict[str, int], dict[str, list[tuple[str, str, str]]]]:
    """The year of each kind's newest lookup, as two digits, and its rows."""
    years = _lookup_years(services)
    rows = {kind: _lookup_rows(services, kind, years[kind]) for kind in AREA_KINDS}
    return years, rows


def _lookup_years(services: list[str]) -> dict[str, int]:
    """The year, as two digits, to read each kind's lookup at.

    The lookups that share figures are read at the newest year ONS has all of
    them and the neighbourhoods for. A lookup read only for names is read at
    its newest year up to that one, as a newer one may hold council codes that
    are not yet today's.

    Raises:
        ValueError: If there is no such year.
    """
    needed = {
        *(lookup.service for lookup in LOOKUPS.values() if not lookup.names_only),
        NEIGHBOURHOODS,
    }
    common = set.intersection(
        *({yy for yy, _, _ in _versions(services, name)} for name in needed)
    )
    if not common:
        msg = f"ONS lists no year with every one of {', '.join(sorted(needed))}."
        raise ValueError(msg)
    shared = max(common)
    years = {}
    for kind in AREA_KINDS:
        lookup = LOOKUPS[kind]
        found = [yy for yy, _, _ in _versions(services, lookup.service) if yy <= shared]
        if not found:
            msg = f"ONS lists no {lookup.service} lookup of 20{shared} or before."
            raise ValueError(msg)
        years[kind] = max(found) if lookup.names_only else shared
    return years


def _versions(services: list[str], name: str) -> list[tuple[int, int, str]]:
    """Every year and version of an ONS lookup: year, version and service name.

    Args:
        services: The names of ONS's services.
        name: The start of the lookup's name, with ``{yy}`` for the year.
    """
    pattern = re.compile(
        name.replace("{yy}", r"(?P<yy>\d\d)", 1).replace("{yy}", "(?P=yy)")
        + r"(?:_?v(?P<version>\d+))?",
        re.IGNORECASE,
    )
    return [
        (int(match["yy"]), int(match["version"] or 1), service)
        for service in services
        if (match := pattern.fullmatch(service))
    ]


def _service(services: list[str], name: str, yy: int) -> str:
    """The newest version of an ONS lookup for a year of codes."""
    return max(found for found in _versions(services, name) if found[0] == yy)[2]


def _lookup_rows(services: list[str], kind: str, yy: int) -> list[tuple[str, str, str]]:
    """Each council's code, with the code and name of an area it is in.

    A council split between areas has a row for each.
    """
    lookup = LOOKUPS[kind]
    council = geo_code_field("LAD", yy)
    code = geo_code_field(lookup.letters, yy)
    area = geo_name_field(lookup.letters, yy)
    rows = _rows(_service(services, lookup.service, yy), f"{council},{code},{area}")
    names = {(row[council], row[code]): row[area] for row in rows}
    return sorted((lad, found, name) for (lad, found), name in names.items())


def _check_councils(
    rows: Mapping[str, list[tuple[str, str, str]]],
    wanted: set[str],
    years: Mapping[str, int],
) -> None:
    """Check that every lookup holds today's councils of the nations it covers.

    A lookup that holds only the councils in an area, as of combined
    authorities, must hold some of them and no others.

    Raises:
        ValueError: If one does not, as when ONS has new councils but no
            lookups for them yet.
    """
    for kind, found in rows.items():
        lookup = LOOKUPS[kind]
        covered = {code for code in wanted if code.startswith(lookup.nations)}
        held = {council for council, _, _ in found}
        if held == covered or (not lookup.every and held and held <= covered):
            continue
        msg = (
            f"ONS's {kind} lookup of 20{years[kind]} does not hold today's "
            f"councils of {nations_label(lookup.nations)}. It may not have "
            "published one for the newest councils yet."
        )
        raise ValueError(msg)


def _council_residents(wanted: set[str]) -> dict[str, int]:
    """Each council's residents at the 2021 Census, by today's code.

    Raises:
        ValueError: If a council has no figure.
    """
    published = _census_residents(resolve_nomis_geography("LAD"))
    residents = {code: int(count) for code, count in bring_forward(published).items()}
    if missing := wanted - set(residents):
        msg = f"Nomis has no residents for {', '.join(sorted(missing))}."
        raise ValueError(msg)
    return residents


def _census_residents(geography: str) -> dict[str, int]:
    """Usual residents at the 2021 Census of each area of a Nomis geography type.

    Raises:
        ValueError: If Nomis sends no rows.
    """
    frame = nw.from_native(
        load_ons(
            CENSUS_RESIDENTS,
            geography=geography,
            measures=20100,
            c2021_restype_3=0,
            select=["geography_code", "obs_value"],
        ),
        eager_only=True,
    )
    codes, counts = frame["geography_code"].to_list(), frame["obs_value"].to_list()
    if not codes:
        msg = f"Nomis sent no residents for {geography}."
        raise ValueError(msg)
    return {str(code): int(count) for code, count in zip(codes, counts, strict=True)}


def _split_councils(rows: list[tuple[str, str, str]]) -> dict[str, set[str]]:
    """The councils that lie in more than one area, and those areas."""
    areas: dict[str, set[str]] = defaultdict(set)
    for council, area, _ in rows:
        areas[council].add(area)
    return {council: found for council, found in areas.items() if len(found) > 1}


def _split_residents(
    services: list[str],
    yy: int,
    split: Mapping[str, set[str]],
    residents: Mapping[str, int],
) -> dict[tuple[str, str], int]:
    """The residents of each part of a council split between partnerships.

    Each of the council's 2021 neighbourhoods goes to the partnership whose
    outline holds its centre. The council's published residents are then
    shared among its parts by the residents of their neighbourhoods. Those are
    published too, but each is altered a little to keep people from being
    identified, so they do not add up to the council's figure exactly.
    """
    if not split:
        return {}
    in_council = _neighbourhoods(services, yy, set(split))
    outlines = _partnership_outlines(services, set().union(*split.values()))
    centres = _neighbourhood_centres(services)
    people = _census_residents(resolve_nomis_geography("LSOA", NEIGHBOURHOOD_YEAR))
    by_part: dict[str, Counter[str]] = defaultdict(Counter)
    for neighbourhood, council in in_council.items():
        if neighbourhood not in centres or neighbourhood not in people:
            msg = f"{neighbourhood} of {council} has no centre or no residents."
            raise ValueError(msg)
        holding = [
            area
            for area in split[council]
            if _inside(centres[neighbourhood], outlines[area])
        ]
        if len(holding) != 1:
            msg = f"{neighbourhood} is in {len(holding)} partnerships of {council}."
            raise ValueError(msg)
        by_part[council][holding[0]] += people[neighbourhood]
    return {
        (council, area): count
        for council, counts in by_part.items()
        for area, count in _shared_out(residents[council], counts).items()
    }


def _neighbourhoods(services: list[str], yy: int, councils: set[str]) -> dict[str, str]:
    """The council of each 2021 neighbourhood in the councils named."""
    neighbourhood = geo_code_field("LSOA", NEIGHBOURHOOD_YEAR)
    council = geo_code_field("LAD", yy)
    rows = _rows(
        _service(services, NEIGHBOURHOODS, yy),
        f"{neighbourhood},{council}",
        _among(council, councils),
    )
    return {row[neighbourhood]: row[council] for row in rows}


def _neighbourhood_centres(services: list[str]) -> dict[str, tuple[float, float]]:
    """The centre of each 2021 neighbourhood, as longitude and latitude."""
    outlines = _newest_service(services, "LSOA", "EW", "BSC", str(NEIGHBOURHOOD_YEAR))
    code = geo_code_field("LSOA", NEIGHBOURHOOD_YEAR)
    rows = _rows(outlines["arcgis_id"], f"{code},LONG,LAT")
    return {row[code]: (row["LONG"], row["LAT"]) for row in rows}


def _partnership_outlines(
    services: list[str], codes: set[str]
) -> dict[str, list[list[list[float]]]]:
    """The outline of each partnership named, as rings of longitude and latitude.

    Raises:
        ValueError: If ONS has no outline for one of them.
    """
    newest = _newest_service(services, "CSP", "EW", "BGC")
    service = newest["arcgis_id"]
    field = geo_code_field("CSP", int(newest["year"]))
    params = {
        "where": _among(field, codes),
        "outFields": field,
        "returnGeometry": "true",
        "outSR": 4326,
        "f": "json",
    }
    answer = _ask(f"{ARCGIS_BASE_URL}/{service}/FeatureServer/0/query", params)
    outlines = {
        feature["attributes"][field]: feature["geometry"]["rings"]
        for feature in answer.get("features", [])
    }
    if missing := codes - set(outlines):
        msg = f"{service} has no outline for {', '.join(sorted(missing))}."
        raise ValueError(msg)
    return outlines


def _among(field: str, codes: set[str]) -> str:
    """A condition that picks the rows whose field holds one of the codes."""
    return f"{field} IN ({','.join(repr(code) for code in sorted(codes))})"


def _inside(point: tuple[float, float], rings: list[list[list[float]]]) -> bool:
    """Whether a point lies inside an outline, holes and islands included.

    A line from the point crosses the outline's rings an odd number of times
    when the point is inside. Each ring ends where it starts.
    """
    x, y = point
    inside = False
    for ring in rings:
        for (x1, y1), (x2, y2) in pairwise(ring):
            if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
                inside = not inside
    return inside


def _shared_out(total: int, weights: Mapping[str, int]) -> dict[str, int]:
    """Share a total in proportion to weights, in whole numbers that add up to it.

    What rounding leaves over goes to the largest share.
    """
    whole = sum(weights.values())
    shares = {key: round(total * weight / whole) for key, weight in weights.items()}
    largest = max(shares, key=lambda key: shares[key])
    shares[largest] += total - sum(shares.values())
    return shares


def _lookup(
    rows: list[tuple[str, str, str]],
    residents: Mapping[str, int],
    parts: Mapping[tuple[str, str], int],
) -> dict[str, Any]:
    """One kind of area: each area's name, and each part of a council in one.

    Raises:
        ValueError: If a council lies in more than one area and its parts have
            no residents of their own.
    """
    split = _split_councils(rows)
    table: list[list[Any]] = []
    for council, area, _ in rows:
        if council not in split:
            table.append([council, area, residents[council]])
        elif (council, area) in parts:
            table.append([council, area, parts[council, area]])
        else:
            msg = f"{council} lies in more than one area, and can't be split."
            raise ValueError(msg)
    names = {area: name for _, area, name in rows}
    return {"names": dict(sorted(names.items())), "parts": table}


def main() -> None:
    """Build the tables and write them beside the package's code."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    services = _services()
    table = build_table(services)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(table, indent=1) + "\n", encoding="utf-8")
    logger.info(
        "Wrote %s: %d councils, %d changes.",
        OUTPUT,
        len(table["councils"]),
        len(table["changes"]),
    )
    # Written after the council codes, so a lookup ONS has not yet published
    # for new councils does not hold those back.
    lookups = build_lookups(services, table["councils"])
    LOOKUPS_OUTPUT.write_text(json.dumps(lookups, indent=1) + "\n", encoding="utf-8")
    logger.info(
        "Wrote %s: %s.",
        LOOKUPS_OUTPUT,
        ", ".join(
            f"{len(lookups['lookups'][kind]['names'])} {kind}" for kind in AREA_KINDS
        ),
    )


if __name__ == "__main__":
    main()
