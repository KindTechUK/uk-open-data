"""
Council codes, today's and the ones before them

A council's code changes when it merges with others or its boundary moves: in
April 2023 Allerdale, Carlisle and Copeland became Cumberland, and in April
2025 Sheffield's code went from E08000019 to E08000039. Sources keep the codes
of the year they were made, so figures from different sources do not line up
until they are in the same year's codes.

This module brings any council code to today's. It also says which county,
community safety partnership and police force area each council is in, for
figures published for those areas. It reads small tables that ship with the
package, built from ONS's Code History Database and lookups, so it needs no
network.

    >>> from uk_open_data.areas import current_code, bring_forward
    >>> current_code("E08000019")
    'E08000039'
    >>> bring_forward({"E07000026": 10, "E07000028": 20, "E07000029": 5})
    {'E06000063': 35.0}
"""

import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from typing import Any

TABLE = "council_codes.json"
FILE_FORMAT = "kindtech-council-codes-1"
LOOKUPS_TABLE = "lookups.json"
LOOKUPS_FORMAT = "kindtech-area-lookups-1"
# The kinds of area a council can be looked up in.
AREA_KINDS = (
    "county",
    "community_safety_partnership",
    "police_force_area",
    "combined_authority",
    "region",
)
# An ONS area code: a letter for the country and eight digits.
_AREA_CODE = re.compile(r"[EKLMNSW]\d{8}")


@dataclass(frozen=True)
class CodeChange:
    """A council code that was retired, and the code that took its place.

    Attributes:
        old_code: The retired code.
        old_name: The council's name under it.
        new_code: The code that took its place. It may itself have been
            retired since: :func:`current_code` follows the chain.
        new_name: The council's name under the new code.
        date: The day the change took effect, as YYYY-MM-DD.
    """

    old_code: str
    old_name: str
    new_code: str
    new_name: str
    date: str


@dataclass(frozen=True)
class CouncilPart:
    """The part of a council that lies in a larger area, and its residents.

    Most councils lie whole in one area of each kind, so their part is the
    whole council. A few lie across more than one community safety
    partnership: Buckinghamshire's four partnerships are its districts from
    before 2020.

    Attributes:
        lad_code: The council's code, today's.
        lad_name: The council's name.
        area_code: The area's code.
        area_name: The area's name.
        residents: How many people lived in this part at the 2021 Census.
        share_of_lad: This part's share of the council's residents, from 0
            to 1. A council's shares add up to 1.
        share_of_area: This part's share of the area's residents, from 0 to 1.
            An area's shares add up to 1.
    """

    lad_code: str
    lad_name: str
    area_code: str
    area_name: str
    residents: int
    share_of_lad: float
    share_of_area: float


@cache
def _shipped(name: str, file_format: str) -> dict[str, Any]:
    """A table that ships with the package, checked to be the format expected."""
    text = files("uk_open_data.areas").joinpath(f"data/{name}").read_text("utf-8")
    table = json.loads(text)
    if table.get("format") != file_format:
        msg = f"{name} is not a {file_format} file."
        raise ValueError(msg)
    return table


def _table() -> dict[str, Any]:
    """The shipped table of today's councils and the changes to their codes."""
    return _shipped(TABLE, FILE_FORMAT)


# The year of ONS's local authority codes that today's codes are.
CODES_YEAR: int = _table()["year"]
# The edition of the Code History Database the table was built from, and its page.
SOURCE_EDITION: str = _table()["edition"]
SOURCE_PAGE: str = _table()["page"]
# The edition of the lookups to counties, partnerships and forces.
LOOKUPS_EDITION: str = _shipped(LOOKUPS_TABLE, LOOKUPS_FORMAT)["edition"]


@cache
def _councils() -> dict[str, str]:
    """Today's councils: code to name."""
    return dict(_table()["councils"])


@cache
def _retirements() -> dict[str, CodeChange]:
    """Each retired code, and the change that retired it."""
    return {change[0]: CodeChange(*change) for change in _table()["changes"]}


@cache
def _successors() -> dict[str, str]:
    """Each retired code and the code that took its place."""
    return {old: change.new_code for old, change in _retirements().items()}


def follow(successors: Mapping[str, str], code: str) -> str:
    """Follow a chain of changes from a code to its end.

    A chain that comes back on itself stops where it would repeat.
    """
    seen: set[str] = set()
    while code in successors and code not in seen:
        seen.add(code)
        code = successors[code]
    return code


def local_authorities() -> dict[str, str]:
    """Return today's councils across the UK: each code and its name."""
    return dict(_councils())


def code_changes() -> list[CodeChange]:
    """Return every change to a council code that the table records."""
    return list(_retirements().values())


def retired(code: str) -> CodeChange | None:
    """Return the change that retired a council code, or None.

    None for a code that is in use today, and for anything that is not a
    council code the table knows. Spaces around the code and its case do not
    count.
    """
    return _retirements().get(str(code).strip().upper())


def current_code(code: str) -> str:
    """Return today's code for a council code from any year.

    Spaces around the code and its case do not count. A code that is already
    today's comes back tidied, and so does any other area code, such as a
    county's. Anything else, such as a name, comes back as it was given.

    Args:
        code: A council code, such as ``"E08000019"``.

    Returns:
        Today's code, such as ``"E08000039"``.
    """
    tidy = str(code).strip().upper()
    if tidy in _successors():
        return follow(_successors(), tidy)
    return tidy if _AREA_CODE.fullmatch(tidy) else code


def todays_codes(codes: Iterable[str]) -> dict[str, str]:
    """Return today's code for each council code given.

    An older code is left out when the council it became is also given by
    today's code, so figures listed under both are not counted twice.

    Args:
        codes: Council codes from any years.

    Returns:
        Each code kept, with today's code for it.
    """
    given = list(codes)
    in_use = {current_code(code) for code in given if retired(code) is None}
    return {
        code: current_code(code)
        for code in given
        if retired(code) is None or current_code(code) not in in_use
    }


def bring_forward(counts: Mapping[str, float]) -> dict[str, float]:
    """Move counts by council to today's codes, adding up merged councils.

    Use it for counts, such as people or households, never for rates: the
    counts of councils that merged are added together. A council whose
    boundary moved a little counts whole under its successor of the same
    name, such as Barnsley in 2025. A council given under an older code and
    under today's counts once, by today's.

    Args:
        counts: A count for each council code, from any year.

    Returns:
        The counts under today's codes. A code the table does not know keeps
        its count under the code as given.

    Raises:
        ValueError: If a count is missing, so a merged council would be
            part-counted.
    """
    for code, count in counts.items():
        if count is None or count != count:  # None or NaN
            msg = f"There is no count for {code}: give a number for every council."
            raise ValueError(msg)
    moved: dict[str, float] = {}
    for code, today in todays_codes(counts).items():
        moved[today] = moved.get(today, 0.0) + float(counts[code])
    return moved


def local_authority_lookup(to: str) -> list[CouncilPart]:
    """Return the county, partnership, police force area or other area of each council.

    Covers the councils of England and Wales, by today's codes. Each council
    lies whole in one county and one police force area, and most in one
    community safety partnership. An English council lies whole in one
    region, and in one combined authority or in none, as most do, and then has
    no row. Wales has no regions or combined authorities. A few lie
    across more than one partnership, such as Buckinghamshire, so each row is
    the part of a council in an area, with the share of residents that both
    sides hold.

    To share a count published for an area among its councils, such as crimes
    by partnership, multiply it by each part's ``share_of_area``. A rate, such
    as a county's vaccination rate, applies to each of its councils as it is.

    Args:
        to: ``"county"``: the county council, or the council itself where
            there is one tier, as for a unitary council or a London borough.
            These are the upper-tier local authorities that DfE and UKHSA
            publish by. ``"community_safety_partnership"``,
            ``"police_force_area"``, ``"combined_authority"``, such as
            Greater Manchester, or ``"region"``, one of England's nine, such as
            the North East.

    Returns:
        A part for each council and area it lies in, in order of council code.

    Raises:
        ValueError: If ``to`` is not one of these.
    """
    if to not in AREA_KINDS:
        msg = f"There is no lookup to '{to}'. Known: {', '.join(AREA_KINDS)}."
        raise ValueError(msg)
    return list(_parts(to))


@cache
def _parts(to: str) -> tuple[CouncilPart, ...]:
    """Each part of a council in an area of one kind, with its shares."""
    table = _shipped(LOOKUPS_TABLE, LOOKUPS_FORMAT)
    lookup = table["lookups"][to]
    councils = table["councils"]
    in_council: Counter[str] = Counter()
    in_area: Counter[str] = Counter()
    for lad, area, residents in lookup["parts"]:
        in_council[lad] += residents
        in_area[area] += residents
    return tuple(
        CouncilPart(
            lad,
            councils[lad],
            area,
            lookup["names"][area],
            residents,
            residents / in_council[lad],
            residents / in_area[area],
        )
        for lad, area, residents in lookup["parts"]
    )
