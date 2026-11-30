"""
Council codes, today's and the ones before them

A council's code changes when it merges with others or its boundary moves: in
April 2023 Allerdale, Carlisle and Copeland became Cumberland, and in April
2025 Sheffield's code went from E08000019 to E08000039. Sources keep the codes
of the year they were made, so figures from different sources do not line up
until they are in the same year's codes.

This module brings any council code to today's. It reads a small table that
ships with the package, built from ONS's Code History Database, so it needs no
network.

    >>> from uk_open_data.areas import current_code, bring_forward
    >>> current_code("E08000019")
    'E08000039'
    >>> bring_forward({"E07000026": 10, "E07000028": 20, "E07000029": 5})
    {'E06000063': 35.0}
"""

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from typing import Any

TABLE = "council_codes.json"
FILE_FORMAT = "kindtech-council-codes-1"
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


@cache
def _table() -> dict[str, Any]:
    """The shipped table of today's councils and the changes to their codes."""
    text = files("uk_open_data.areas").joinpath(f"data/{TABLE}").read_text("utf-8")
    table = json.loads(text)
    if table.get("format") != FILE_FORMAT:
        msg = f"{TABLE} is not a {FILE_FORMAT} file."
        raise ValueError(msg)
    return table


# The year of ONS's local authority codes that today's codes are.
CODES_YEAR: int = _table()["year"]
# The edition of the Code History Database the table was built from, and its page.
SOURCE_EDITION: str = _table()["edition"]
SOURCE_PAGE: str = _table()["page"]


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
