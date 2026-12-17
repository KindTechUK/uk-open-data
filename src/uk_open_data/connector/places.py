"""Describe a place in England or Wales from open data, as totals only.

A place is a local authority (by name or code), a neighbourhood (a 2021 LSOA
code) or a postcode district such as ``SE13``. A full postcode is not accepted,
because nothing tells a venue's postcode from a person's home; it is not looked
up and the answer asks for the district or the place name. The answer comes
from the nation's own index: the English Indices of Deprivation 2025, or the
Welsh Index of Multiple Deprivation 2025. A postcode district is looked up
in the postcode table on this machine when one is installed, and through
postcodes.io when not; the answer says which.

    >>> from uk_open_data.connector import describe_place
    >>> answer = describe_place("Lewisham")
    >>> answer["status"]
    'found'
"""

import logging
import re
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from functools import lru_cache
from typing import Any

import narwhals.stable.v2 as nw
import requests

from uk_open_data import _caches
from uk_open_data._nations import nations_label
from uk_open_data.analyses._answers import names
from uk_open_data.analyses._deprivation import (
    COVERAGE,
    INDICES,
    Index,
    KeptIndexError,
    load_index,
    todays_council,
)
from uk_open_data.analyses._steps import (
    AlsoNamed,
    WiderArea,
    also_named,
    kinds_holding,
    name_key,
    parts_note,
    place_key,
    places_by_key,
    wider_area,
    wider_areas,
)
from uk_open_data.analyses.sources import POSTCODES_IO, installed_postcode_lookup
from uk_open_data.areas import current_code, local_authorities, retired
from uk_open_data.connector.privacy import (
    ensure_totals_only,
    looks_like_postcode,
    source_failure,
)
from uk_open_data.postcodes import (
    PostcodeTableError,
    district_to_local_authorities,
    lookup_outcodes,
    postcode_table_path,
)

logger = logging.getLogger(__name__)

MAX_MATCHES = 10
FULL_POSTCODE = (
    "A full postcode is not accepted here, because this tool cannot tell a "
    "venue's postcode from a person's home. It was not looked up or sent "
    "anywhere. Give the first half of the postcode, such as SE13, or the name "
    "of the council area."
)
ADDRESS = (
    "That looks like a street address. Do not send an address to this tool: it "
    "describes areas, not buildings, and an address can be a person's home. It "
    "was not looked up or sent anywhere. Give the name of the council area, or "
    "the first half of the postcode, such as SE13."
)
PART_OF_A_NAME = (
    "That is part of the name of each local authority listed, so it may mean "
    "one of them or a wider area, such as a county. This describes one local "
    "authority at a time. Ask which one is meant, then call again with its code."
)
NO_POSTCODE_TABLE = (
    "The postcode table kept on this server could not be read. This is a fault "
    "on the server, not in what you asked."
)

NO_DOMAINS = (
    "The copy of the deprivation index kept on this machine does not hold the "
    "types of deprivation, so that table is left out."
)

_LSOA_CODE = re.compile(r"^[EW]01\d{6}$")
_AUTHORITY_CODE = re.compile(r"^(?:E0[6-9]|W06)\d{6}$")
# Every council in the UK, by the keys its code, its name and its older names
# give, so a council named in full is matched as the analyses match it.
_COUNCILS = places_by_key(local_authorities())
# The names of the councils of Wales, and the words that identify each, to
# tell before the Welsh index is loaded whether a name may be in Wales.
_WELSH_AUTHORITIES = tuple(
    name for code, name in local_authorities().items() if code.startswith("W")
)
_WELSH_KEYS = tuple(name_key(name) for name in _WELSH_AUTHORITIES)
# The words that identify each council in a nation no index covers, so part of
# such a name, such as Orkney, is not covered rather than not found.
_UNCOVERED_KEYS = tuple(
    name_key(name)
    for code, name in local_authorities().items()
    if code[:1] not in INDICES
)
_OTHER_NATION_CODE = re.compile(r"^[SN]\d{8}$|^95[A-Z]{2}\d{2}(S\d)?$")
_OUTCODE = re.compile(r"^[A-Z]{1,2}\d[A-Z\d]?$")
_POSTCODE_INSIDE = re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]? ?\d[A-Z]{2}\b")
_BUILDING_NUMBER = re.compile(r"\b\d+[A-Z]?\b")
_STREET_WORD = re.compile(
    r"\b(?:STREET|ST|ROAD|RD|LANE|LN|AVENUE|AVE|CLOSE|DRIVE|WAY|COURT|CRESCENT"
    r"|TERRACE|GARDENS|GROVE|SQUARE|PLACE|WALK|MEWS|ROW|HILL|FLAT|UNIT"
    r"|APARTMENT|HOUSE)\b"
)

_BASE_COLUMNS = [
    "geography_code",
    "geography_name",
    "lad_code",
    "lad_name",
    "imd_rank",
    "imd_decile",
    "population",
]


def _columns(index: Index) -> list[str]:
    """The columns read from a nation's index."""
    return [
        *_BASE_COLUMNS,
        *(f"{domain}_decile" for domain in index.domains),
        *(f"{domain}_rank" for domain in index.domains),
    ]


def _caveats(index: Index) -> list[str]:
    """What the figures cannot say, for the nation a place is in."""
    return [
        index.ranks,
        "Not everyone in a deprived neighbourhood is deprived, and many deprived "
        "people live elsewhere.",
        f"Deciles compare neighbourhoods across {index.name} only. They cannot be "
        f"compared with {index.others}.",
    ]


def describe_place(place: str) -> dict[str, Any]:
    """Describe a place in England or Wales using its nation's index of deprivation.

    Args:
        place: A local authority name (``"Lewisham"``) or code
            (``"E09000023"``), a wider area's name (``"Kent"``) or code
            (``"E10000016"``), a 2021 LSOA code (``"E01003189"``) or a
            postcode district (``"SE13"``). Not a full postcode and not a
            street address.

    Returns:
        A dict of plain JSON types. ``status`` is one of ``found``, ``choose``
        (several places match, an area with several councils is named, such
        as London, Kent or Berkshire, or a name is only part of a council's,
        such as Tyneside; ``matches`` lists them), ``not_found``,
        ``not_covered`` (outside England and Wales), ``not_accepted`` (a full
        postcode or a street address, which is never looked up or repeated) or
        ``unavailable`` (a data source could not be reached, turned the request
        away or does not hold the figures, or a table kept on the server could
        not be read: the message says whether asking again could help). When
        found it carries ``place``, ``figures``, ``tables``,
        ``caveats``, ``warnings``, ``sources`` and ``privacy``, in the same
        shapes an analysis result uses.
    """
    text = " ".join(str(place).split()).upper()
    if not text:
        return _status(
            "not_found", "Give a place name, a postcode district or an area code."
        )
    if looks_like_postcode(text):
        return _status("not_accepted", FULL_POSTCODE)
    if _looks_like_address(text):
        return _status("not_accepted", ADDRESS)
    try:
        return ensure_totals_only(_describe(text))
    except KeptIndexError:
        logger.warning("The kept copy of the deprivation index could not be read.")
        return _status(
            "unavailable",
            "The deprivation figures kept on this server could not be read. This "
            "is a fault on the server, not in what you asked.",
        )
    except PostcodeTableError:
        logger.warning("The postcode table kept on this server could not be read.")
        return _status("unavailable", NO_POSTCODE_TABLE)
    except requests.RequestException as error:
        return _status("unavailable", source_failure(logger, error))


@_caches.register
def clear_cache() -> None:
    """Forget the deprivation data held in memory, so the next call loads it."""
    _nation.cache_clear()


def _looks_like_address(text: str) -> bool:
    """Whether upper-case ``text`` reads as the address of a building.

    That is a postcode inside other words, or a number beside a word a street
    or building name ends in. No council's name holds a number, so a place
    this tool can describe is never taken for an address.
    """
    if _POSTCODE_INSIDE.search(text):
        return True
    return bool(_BUILDING_NUMBER.search(text) and _STREET_WORD.search(text))


def _describe(text: str) -> dict[str, Any]:
    """Work out what kind of place ``text`` names and describe it."""
    if _OTHER_NATION_CODE.match(text):
        return _not_covered()
    if _LSOA_CODE.match(text):
        return _describe_neighbourhood(text, matched_from="neighbourhood_code")
    if _AUTHORITY_CODE.match(text):
        return _describe_council_code(text)
    if _OUTCODE.match(text):
        return _describe_outcode(text)
    code = _COUNCILS.get(place_key(text))
    if code is not None:
        if code[:1] not in INDICES:
            return _not_covered()
        return _describe_council_named(text, code)
    # An area of several councils, such as Kent, is answered with a choice of
    # them, not with a council whose name holds it, as South Gloucestershire's
    # holds "Gloucestershire".
    area = wider_area(text)
    if area is not None:
        return _choose_in_area(area)
    codes = _by_part_of_name(text, "E")
    if _names_part_of(text, _WELSH_KEYS):
        codes += _by_part_of_name(text, "W")
    # A copy of the index kept on this machine may name a council unlike ONS.
    in_full = _named_in_full(codes, text)
    if in_full:
        return _describe_authorities(in_full, "name")
    # Only part of a council's name, so it may mean a wider area, as Tyneside.
    if codes:
        return _choose_from(
            codes, PART_OF_A_NAME + _cut_short(len(codes)) + _wider_named(text)
        )
    if _names_part_of(text, _UNCOVERED_KEYS):
        return _not_covered()
    return _not_found(_wider_named(text))


def _choose_in_area(area: WiderArea) -> dict[str, Any]:
    """Ask which of an area's councils is meant, of those the index holds.

    A copy of the index kept on this machine may hold only some councils, and
    one it does not hold would not be found when asked for by its code.
    """
    held = {
        code: name
        for code, name in area.councils.items()
        if code in _authority_names(code[:1])
    }
    if not held:
        return _not_found()
    given = "name" if area.code is None else "code"
    some = " The figures here cover only those listed." if held != area.councils else ""
    return _choose(
        held,
        f"That is the {given} of {kinds_holding(area)}.{parts_note(area)} This "
        f"describes one at a time.{some} Ask which one is meant, then call again "
        "with its code.",
    )


def _cut_short(matched: int) -> str:
    """Say how many councils matched, when there are more than are listed."""
    if matched <= MAX_MATCHES:
        return ""
    return (
        f" {matched} local authorities have that in their name, and the first "
        f"{MAX_MATCHES} are listed: ask for more of the name to narrow it."
    )


def _wider_named(text: str) -> str:
    """Name the wider areas whose names hold ``text``'s words, if any do."""
    wanted = name_key(text)
    if not wanted:
        return ""
    named = sorted(
        area.name
        for key, area in wider_areas().items()
        if area.code is None and _holds_words(key, wanted)
    )
    if not named:
        return ""
    return (
        f" These wider areas have that in their name: {', '.join(named)}. Ask for "
        "one by name to list its local authorities."
    )


def _names_part_of(text: str, keys: tuple[str, ...]) -> bool:
    """Whether ``text`` is one of these councils' names, or part of one.

    It is asked before an index is loaded, so a name found only in England
    does not load the Welsh index.
    """
    wanted = name_key(text)
    return bool(wanted) and any(_holds_words(key, wanted) for key in keys)


def _holds_words(key: str, wanted: str) -> bool:
    """Whether a name's words, as :func:`name_key` gives them, hold ``wanted``'s."""
    return f" {wanted} " in f" {key} "


def _describe_outcode(outcode: str) -> dict[str, Any]:
    """Describe the local authority, or authorities, a postcode district covers."""
    found = _authorities_for_outcode(outcode)
    if not found:
        return _status("not_found", "That postcode district was not found.")
    codes = [
        today
        for code in found
        if _AUTHORITY_CODE.match(code)
        and (today := current_code(code)) in _authority_names(code[:1])
    ]
    if not codes:
        return _not_covered()
    answer = _describe_authorities(codes, "postcode_district")
    answer.setdefault("warnings", []).append(
        "A postcode district is not a statistical area. The figures are for the "
        "whole local authority it falls in."
    )
    return _record_lookup(answer, "One postcode district")


def _authorities_for_outcode(outcode: str) -> list[str]:
    """Local authority codes a postcode district reaches, in and out of England.

    Read from the postcode table on this machine when one is installed.
    Otherwise postcodes.io is asked; it answers with names, so an authority
    outside England and Wales comes back as its name and is dropped by the
    caller.
    """
    if postcode_table_path() is not None:
        return district_to_local_authorities(outcode)
    found = nw.from_native(lookup_outcodes(outcode), eager_only=True).rows(named=True)
    districts = found[0]["admin_districts"] if found and found[0]["valid"] else None
    if not districts:
        return []
    listed = f", {districts}, ".casefold()
    codes = _listed_authorities(listed, "E")
    if any(f", {name}, ".casefold() in listed for name in _WELSH_AUTHORITIES):
        codes |= _listed_authorities(listed, "W")
    return sorted(codes) or [districts]


def _listed_authorities(listed: str, nation: str) -> set[str]:
    """Codes of a nation's local authorities whose names are in ``listed``."""
    return {
        code
        for code, name in _authority_names(nation).items()
        if f", {name}, ".casefold() in listed
    }


def _describe_authorities(codes: list[str], matched_from: str) -> dict[str, Any]:
    """Describe one local authority, or ask the caller to choose between several."""
    if not codes:
        return _not_found()
    if len(codes) > 1:
        return _choose_from(
            codes,
            "More than one local authority matched. Ask which one is meant, then "
            "call again with its code.",
        )
    return _describe_authority(codes[0], matched_from)


def _choose_from(codes: list[str], message: str) -> dict[str, Any]:
    """Ask the caller to choose between these councils, at most MAX_MATCHES."""
    return _choose(
        {code: _authority_names(code[:1])[code] for code in codes[:MAX_MATCHES]},
        message,
    )


def _choose(councils: dict[str, str], message: str) -> dict[str, Any]:
    """Ask the caller to choose between these councils, given by code and name."""
    matches = [
        {"kind": "local_authority", "code": code, "name": name}
        for code, name in councils.items()
    ]
    return {**_status("choose", message), "matches": matches, "privacy": _privacy()}


def _describe_authority(code: str, matched_from: str) -> dict[str, Any]:
    """Totals for one local authority, from its nation's index."""
    index = INDICES[code[:1]]
    nation = _nation(index.nation)
    rows = nation.by_authority[code]
    domains = [_domain_table(rows, index)] if _holds_domains(rows, index) else []
    return {
        "status": "found",
        "place": {
            "kind": "local_authority",
            "code": code,
            "name": rows[0]["lad_name"],
            "matched_from": matched_from,
            "coverage": index.name,
        },
        "figures": _authority_figures(rows, nation.share_most_deprived_20, index),
        "tables": [_decile_table(rows), *domains],
        "caveats": _caveats(index),
        "warnings": [] if domains else [NO_DOMAINS],
        "sources": [dict(source) for source in nation.sources],
        "privacy": _privacy(),
    }


def _describe_neighbourhood(code: str, matched_from: str) -> dict[str, Any]:
    """Figures for one neighbourhood (2021 LSOA) and its local authority."""
    index = INDICES[code[:1]]
    nation = _nation(index.nation)
    row = nation.by_code.get(code)
    if row is None:
        return _status("not_found", "That neighbourhood code was not found.")
    authority = nation.by_authority[row["lad_code"]]
    domains = (
        [_neighbourhood_domain_table(row, index)]
        if _holds_domains([row], index)
        else []
    )
    return {
        "status": "found",
        "place": {
            "kind": "neighbourhood",
            "code": code,
            "name": row["geography_name"],
            "local_authority": {"code": row["lad_code"], "name": row["lad_name"]},
            "matched_from": matched_from,
            "coverage": index.name,
        },
        "figures": _neighbourhood_figures(row, authority, len(nation.rows), index),
        "tables": domains,
        "caveats": _caveats(index),
        "warnings": [] if domains else [NO_DOMAINS],
        "sources": [dict(source) for source in nation.sources],
        "privacy": _privacy(),
    }


def _authority_figures(
    rows: list[dict[str, Any]], nation_share: float | None, index: Index
) -> list[dict[str, Any]]:
    """Headline figures for a local authority.

    ``nation_share`` is the share of the nation's residents who live in its
    most deprived 20% of neighbourhoods, for comparison.
    """
    residents = _residents(rows)
    most_10 = [row for row in rows if row["imd_decile"] == 1]
    most_20 = [row for row in rows if row["imd_decile"] <= 2]
    return [
        _figure("neighbourhoods", "Neighbourhoods (2021 LSOAs)", len(rows), "count"),
        _figure("residents", "Residents", residents, "people", "Mid-2022 estimate."),
        _figure(
            "share_neighbourhoods_most_deprived_10",
            f"Neighbourhoods among the most deprived 10% in {index.name}",
            _percent(len(most_10), len(rows)),
            "percent",
        ),
        _figure(
            "share_neighbourhoods_most_deprived_20",
            f"Neighbourhoods among the most deprived 20% in {index.name}",
            _percent(len(most_20), len(rows)),
            "percent",
        ),
        _figure(
            "share_residents_most_deprived_20",
            "Residents living in those most deprived 20% of neighbourhoods",
            _percent(_residents(most_20), residents),
            "percent",
        ),
        _figure(
            f"{index.name.lower()}_share_residents_most_deprived_20",
            f"The same share for {index.name} as a whole, for comparison",
            nation_share,
            "percent",
        ),
    ]


def _neighbourhood_figures(
    row: dict[str, Any],
    authority: list[dict[str, Any]],
    nation_total: int,
    index: Index,
) -> list[dict[str, Any]]:
    """Headline figures for one neighbourhood."""
    most_20 = [r for r in authority if r["imd_decile"] <= 2]
    return [
        _figure(
            "imd_decile",
            "Deprivation decile",
            row["imd_decile"],
            "decile",
            f"1 is the most deprived 10% of neighbourhoods in {index.name}, 10 the "
            "least.",
        ),
        _figure(
            "imd_rank",
            "Deprivation rank",
            row["imd_rank"],
            "rank",
            f"Out of {nation_total:,} neighbourhoods in {index.name}. 1 is the most "
            "deprived.",
        ),
        _figure(
            "residents", "Residents", row["population"], "people", "Mid-2022 estimate."
        ),
        _figure(
            "local_authority_share_neighbourhoods_most_deprived_20",
            f"Neighbourhoods in {row['lad_name']} among the most deprived 20% in "
            f"{index.name}",
            _percent(len(most_20), len(authority)),
            "percent",
        ),
    ]


def _decile_table(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Neighbourhoods and residents by national deprivation decile."""
    residents = _residents(rows)
    table_rows = []
    for decile in range(1, 11):
        in_decile = [row for row in rows if row["imd_decile"] == decile]
        table_rows.append(
            {
                "imd_decile": decile,
                "neighbourhoods": len(in_decile),
                "residents": _residents(in_decile),
                "share_of_residents": _percent(_residents(in_decile), residents),
            }
        )
    return {
        "id": "by_decile",
        "title": "Neighbourhoods and residents by deprivation decile (1 is the "
        "most deprived)",
        "columns": [
            "imd_decile",
            "neighbourhoods",
            "residents",
            "share_of_residents",
        ],
        "rows": table_rows,
        "detail": False,
    }


def _domain_table(rows: list[dict[str, Any]], index: Index) -> dict[str, Any]:
    """Share of neighbourhoods in the most deprived 20% for each domain."""
    table_rows: list[dict[str, Any]] = []
    for domain, label in index.domains.items():
        most_20 = [row for row in rows if row[f"{domain}_decile"] <= 2]
        table_rows.append(
            {
                "domain": label,
                "neighbourhoods_most_deprived_20": len(most_20),
                "share_of_neighbourhoods": _percent(len(most_20), len(rows)),
            }
        )
    table_rows.sort(key=lambda r: r["neighbourhoods_most_deprived_20"], reverse=True)
    return {
        "id": "by_domain",
        "title": f"Neighbourhoods among the most deprived 20% in {index.name}, by "
        "type of deprivation",
        "columns": [
            "domain",
            "neighbourhoods_most_deprived_20",
            "share_of_neighbourhoods",
        ],
        "rows": table_rows,
        "detail": False,
    }


def _neighbourhood_domain_table(row: dict[str, Any], index: Index) -> dict[str, Any]:
    """One neighbourhood's decile and rank for each type of deprivation."""
    table_rows = [
        {
            "domain": label,
            "decile": row[f"{domain}_decile"],
            "rank": row[f"{domain}_rank"],
        }
        for domain, label in index.domains.items()
    ]
    return {
        "id": "by_domain",
        "title": "Decile and rank by type of deprivation (1 is the most deprived)",
        "columns": ["domain", "decile", "rank"],
        "rows": sorted(table_rows, key=lambda r: r["rank"]),
        "detail": False,
    }


def _describe_council_named(text: str, code: str) -> dict[str, Any]:
    """Describe the council a name finds, warning of a wider area named alike.

    Dorset is the council, though Dorset's police force area holds Bournemouth,
    Christchurch and Poole too.
    """
    answer = _describe_authorities(_by_authority_code(code), "name")
    also = also_named(text) if "place" in answer else None
    if also is not None:
        answer.setdefault("warnings", []).append(f"{also.said} {_ask_for(also)}")
    return answer


def _ask_for(also: AlsoNamed) -> str:
    """Say how to describe the councils a larger area adds, of those held.

    A copy of the index kept on this machine may hold only some councils, and
    one it does not hold would not be found when asked for by name.
    """
    missing = [
        name
        for code, name in also.added.items()
        if code not in _authority_names(code[:1])
    ]
    if len(missing) == len(also.added):
        return f"The figures here do not cover {also.them}."
    ask = f"Ask for {also.them} by name to describe {also.them} too."
    if not missing:
        return ask
    return f"{ask} The figures here do not cover {names(missing, 'or', len(missing))}."


def _describe_council_code(code: str) -> dict[str, Any]:
    """Describe the council a code names, from any year, by today's code.

    An older code is answered under today's, with a warning that says when it
    stopped being used.
    """
    today = current_code(code)
    answer = _describe_authorities(_by_authority_code(today), "local_authority_code")
    change = retired(code)
    if change is not None and "place" in answer:
        last_day = date.fromisoformat(change.date) - timedelta(days=1)
        answer.setdefault("warnings", []).append(
            f"{code} was {change.old_name}'s code until "
            f"{last_day.day} {last_day:%B %Y}. The council for it today is "
            f"{answer['place']['name']} ({today})."
        )
    return answer


def _by_authority_code(code: str) -> list[str]:
    """The code itself, when it is a local authority in its nation's index."""
    return [code] if code in _authority_names(code[:1]) else []


def _by_part_of_name(text: str, nation: str) -> list[str]:
    """Codes of a nation's local authorities whose name holds ``text``'s words."""
    wanted = name_key(text)
    if not wanted:
        return []
    keys = _nation(nation).keys
    return [code for code, key in keys.items() if _holds_words(key, wanted)]


def _named_in_full(codes: list[str], text: str) -> list[str]:
    """Those of these councils whose name in their nation's index is ``text``."""
    wanted = name_key(text)
    return [code for code in codes if _nation(code[:1]).keys[code] == wanted]


def _authority_names(nation: str) -> dict[str, str]:
    """A nation's local authority codes and names, in name order."""
    return _nation(nation).names


@dataclass(frozen=True)
class _Nation:
    """A nation's index as this tool reads it, with the lookups it needs.

    Attributes:
        rows: Every neighbourhood, with its deprivation figures.
        sources: The sources to cite, saying when a kept copy was read.
        by_code: Each neighbourhood by its code.
        by_authority: The neighbourhoods of each local authority, by its code.
        names: Each local authority's name by its code, in name order.
        keys: The words that identify each local authority's name.
        share_most_deprived_20: The share of the nation's residents who live
            in its most deprived 20% of neighbourhoods.
    """

    rows: list[dict[str, Any]]
    sources: tuple[dict[str, Any], ...]
    by_code: dict[str, dict[str, Any]]
    by_authority: dict[str, list[dict[str, Any]]]
    names: dict[str, str]
    keys: dict[str, str]
    share_most_deprived_20: float | None


@lru_cache(maxsize=len(INDICES))
def _nation(nation: str) -> _Nation:
    """Load a nation's index once, and build what each answer looks up.

    A copy kept on this machine is read when there is one (see
    :func:`uk_open_data.imd.keep_imd`), and the sources then say so.
    """
    index = INDICES[nation]
    loaded, note = load_index(index)
    frame = nw.from_native(loaded, eager_only=True)
    rows = [
        {key: _plain(value) for key, value in row.items()}
        for row in frame.select(_columns(index)).rows(named=True)
    ]
    by_authority: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        # The council as it is today, whichever year's codes the index uses.
        row["lad_code"], row["lad_name"] = todays_council(
            row["lad_code"], row["lad_name"]
        )
        by_authority.setdefault(row["lad_code"], []).append(row)
    names = {code: places[0]["lad_name"] for code, places in by_authority.items()}
    names = dict(sorted(names.items(), key=lambda item: item[1]))
    most_20 = [row for row in rows if row["imd_decile"] <= 2]
    return _Nation(
        rows=rows,
        sources=tuple(asdict(source) for source in index.cite(note)),
        by_code={row["geography_code"]: row for row in rows},
        by_authority=by_authority,
        names=names,
        keys={code: name_key(name) for code, name in names.items()},
        share_most_deprived_20=_percent(_residents(most_20), _residents(rows)),
    )


def _holds_domains(rows: list[dict[str, Any]], index: Index) -> bool:
    """Whether ``rows`` hold the types of deprivation. A kept copy may not."""
    return all(
        row[f"{domain}_{part}"] is not None
        for row in rows
        for domain in index.domains
        for part in ("decile", "rank")
    )


def _plain(value: Any) -> Any:
    """Turn a DataFrame cell into a plain ``str``, ``int`` or ``None``."""
    if value is None or isinstance(value, str):
        return value
    if value != value:  # NaN
        return None
    return int(value)


def _residents(rows: list[dict[str, Any]]) -> int:
    """Total residents across ``rows``."""
    return sum(row["population"] or 0 for row in rows)


def _percent(part: int, whole: int) -> float | None:
    """``part`` as a percentage of ``whole``, to one decimal place."""
    return round(100 * part / whole, 1) if whole else None


def _figure(
    figure_id: str, label: str, value: Any, unit: str, note: str = ""
) -> dict[str, Any]:
    """One headline figure, in the shape an analysis result uses."""
    return {
        "id": figure_id,
        "label": label,
        "value": value,
        "unit": unit,
        "note": note,
        "suppressed": False,
    }


def _privacy() -> dict[str, Any]:
    """The privacy block for an answer built only from published totals."""
    return {
        "row_level_output": False,
        "sent_to_third_parties": [],
        "notes": [
            "Built from published statistics about areas. Nothing here is about "
            "an individual."
        ],
    }


def _record_lookup(answer: dict[str, Any], what: str) -> dict[str, Any]:
    """Say how a postcode was placed, and whether it left this machine."""
    if "privacy" not in answer:
        return answer
    if postcode_table_path() is not None:
        source = installed_postcode_lookup()
        answer["privacy"]["notes"].append(
            f"{what} was looked up on this machine. It was not sent anywhere and "
            "is not repeated in this answer."
        )
    else:
        source = POSTCODES_IO
        answer["privacy"]["sent_to_third_parties"] = [
            f"{what} was sent to postcodes.io to find its area. It is not "
            "repeated in this answer."
        ]
    if answer["status"] == "found":
        answer["sources"] = [*answer["sources"], asdict(source)]
    return answer


def _not_found(also: str = "") -> dict[str, Any]:
    """The answer when no local authority matched what was asked.

    Args:
        also: More to say, such as the wider areas whose names hold the words.
    """
    return _status(
        "not_found",
        f"No local authority in {nations_label(INDICES, 'or')} matched. Try the "
        f"council's name, a postcode district such as SE13, or an area code.{also}",
    )


def _not_covered() -> dict[str, Any]:
    """The answer for a place outside England and Wales."""
    return _status(
        "not_covered",
        "That place is outside England and Wales. Only England and Wales are "
        "covered so far.",
    )


def _status(status: str, message: str) -> dict[str, Any]:
    """An answer that carries no figures, only what happened."""
    return {"status": status, "message": message, "coverage": COVERAGE}
