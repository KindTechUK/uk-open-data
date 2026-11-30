"""Each nation's own index of deprivation, as the analyses and the connector read it.

Each nation ranks only its own neighbourhoods, so a decile in England and a
decile in Wales are not the same measure. A result reads one nation's index.
Everything that differs between the nations' indices is said here, once.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import narwhals as nw

from uk_open_data._nations import ADJECTIVES, NATIONS, nation_of, nations_label
from uk_open_data.analyses._inputs import is_blank
from uk_open_data.analyses._model import Source
from uk_open_data.analyses.sources import (
    IOD_2025,
    WALES_RESIDENTS,
    WIMD_2025,
    kept_copy,
)
from uk_open_data.areas import current_code, local_authorities, retired
from uk_open_data.imd import imd_path, kept_imd_note, load_imd
from uk_open_data.imd.api import WALES_2025_DOMAINS

# The release of each nation's index that the analyses read.
YEAR = 2025


class KeptIndexError(ValueError):
    """The copy of an index kept on this machine could not be read."""


@dataclass(frozen=True)
class Index:
    """A nation's own index of deprivation.

    Attributes:
        nation: The nation's letter, the first of its area codes.
        title: The index, as its publisher names it.
        ranks: A sentence on what the index ranks, for a caveat.
        domains: The types of deprivation it ranks: column prefix to label.
        sources: What to cite for it, in order.
    """

    nation: str
    title: str
    ranks: str
    domains: Mapping[str, str]
    sources: tuple[Source, ...]

    @property
    def name(self) -> str:
        """The nation, as a person names it, such as "England"."""
        return NATIONS[self.nation]

    @property
    def adjective(self) -> str:
        """The nation as a word before a noun, such as "English"."""
        return ADJECTIVES[self.nation]

    @property
    def a_neighbourhood(self) -> str:
        """One of the nation's neighbourhoods, such as "an English neighbourhood"."""
        article = "an" if self.adjective[0] in "AEIOU" else "a"
        return f"{article} {self.adjective} neighbourhood"

    @property
    def others(self) -> str:
        """The other nations, such as "Wales, Scotland or Northern Ireland"."""
        return nations_label((n for n in NATIONS if n != self.nation), "or")

    def cite(self, note: str | None) -> list[Source]:
        """The sources to cite, as a copy kept on this machine when there is a note."""
        return [s if note is None else kept_copy(s, note) for s in self.sources]


ENGLAND = Index(
    nation="E",
    title="English Indices of Deprivation 2025",
    ranks=(
        "The Indices of Deprivation rank neighbourhoods against each other. They "
        "do not measure how deprived any one person or household is."
    ),
    domains={
        "income": "Income",
        "employment": "Employment",
        "education": "Education, skills and training",
        "health": "Health and disability",
        "crime": "Crime",
        "housing": "Barriers to housing and services",
        "living_environment": "Living environment",
    },
    sources=(IOD_2025,),
)
WALES = Index(
    nation="W",
    title="Welsh Index of Multiple Deprivation 2025",
    ranks=(
        "The Welsh Index of Multiple Deprivation ranks neighbourhoods against "
        "each other. It does not measure how deprived any one person or "
        "household is."
    ),
    domains={
        prefix: label for label, prefix in WALES_2025_DOMAINS.items() if prefix != "imd"
    },
    sources=(WIMD_2025, WALES_RESIDENTS),
)
INDICES = {index.nation: index for index in (ENGLAND, WALES)}
# The nations the indices cover, such as "England and Wales".
COVERAGE = nations_label(INDICES)

# The 22 local authorities of Wales, to tell which nation a council named in
# words is in before any index is loaded. Wales's councils have not changed
# since 1996.
WELSH_AUTHORITIES = (
    "Blaenau Gwent",
    "Bridgend",
    "Caerphilly",
    "Cardiff",
    "Carmarthenshire",
    "Ceredigion",
    "Conwy",
    "Denbighshire",
    "Flintshire",
    "Gwynedd",
    "Isle of Anglesey",
    "Merthyr Tydfil",
    "Monmouthshire",
    "Neath Port Talbot",
    "Newport",
    "Pembrokeshire",
    "Powys",
    "Rhondda Cynon Taf",
    "Swansea",
    "Torfaen",
    "Vale of Glamorgan",
    "Wrexham",
)
# Words that do not tell one council from another, such as "council" or "the".
_NAME_NOISE = re.compile(
    r"\b(?:(?:london |royal |metropolitan )?borough(?: council)?(?: of)?"
    r"|(?:city|county|district) council|council|(?:city|county) of|the)\b"
)
_AREA_CODE = re.compile(r"^[A-Z]\d{8}$")
_COLUMNS = (
    "geography_code",
    "geography_name",
    "lad_code",
    "lad_name",
    "imd_decile",
    "population",
)


@dataclass(frozen=True)
class Area:
    """One neighbourhood from a nation's index."""

    code: str
    name: str
    lad_code: str
    lad_name: str
    decile: int
    residents: float


def load_index(index: Index) -> tuple[Any, str | None]:
    """Load a nation's index, from a copy kept on this machine when there is one.

    Returns:
        The index as ``load_imd`` returns it, and the note the copy was kept
        with, or None when the index was downloaded.

    Raises:
        KeptIndexError: If the copy kept on this machine cannot be read.
    """
    kept = imd_path(YEAR, index.name) is not None
    try:
        return load_imd(nation=index.name, year=YEAR), kept_imd_note(YEAR, index.name)
    except ValueError as error:
        if not kept:
            raise
        msg = (
            f"The {index.adjective} deprivation index kept on this machine could "
            "not be read. Fetch it again with "
            f"uk_open_data.imd.download_imd({YEAR}, {index.name!r})."
        )
        raise KeptIndexError(msg) from error


def areas_from(loaded: Any) -> dict[str, Area]:
    """One record per neighbourhood, from an index as ``load_imd`` returns it.

    Each neighbourhood's local authority is given as it is today: see
    :func:`todays_council`.
    """
    frame = nw.from_native(loaded, eager_only=True)
    columns = [frame[name].to_list() for name in _COLUMNS]
    areas = {}
    for code, name, lad_code, lad_name, decile, residents in zip(*columns, strict=True):
        today, today_name = todays_council(str(lad_code), str(lad_name))
        areas[str(code)] = Area(
            code=str(code),
            name=str(name),
            lad_code=today,
            lad_name=today_name,
            decile=int(decile),
            residents=0.0 if is_blank(residents) else float(residents),
        )
    return areas


@lru_cache(maxsize=1024)
def todays_council(code: str, name: str) -> tuple[str, str]:
    """A council's code and name today, for one an index gives by any year's code.

    A council whose code moved takes today's name, so councils that merged
    share one name.
    """
    if retired(code) is None:
        return current_code(code), name
    today = current_code(code)
    return today, local_authorities().get(today, name)


def name_key(name: str) -> str:
    """Reduce a council or area name to the words that identify it."""
    plain = re.sub(r"[^a-z0-9 ]", " ", name.casefold().replace("&", " and "))
    return " ".join(_NAME_NOISE.sub(" ", " ".join(plain.split())).split())


_WELSH_KEYS = tuple(name_key(name) for name in WELSH_AUTHORITIES)


def names_welsh_authority(text: str) -> bool:
    """Whether ``text`` names a local authority in Wales, or part of its name."""
    wanted = name_key(text)
    return bool(wanted) and any(f" {wanted} " in f" {key} " for key in _WELSH_KEYS)


def nations_named(places: Iterable[str]) -> set[str]:
    """The nations a list of places names, as letters.

    A nation's name, an area code and the name of a Welsh local authority each
    say which nation they are in. Any other name is taken to be in England,
    where most local authorities are.
    """
    nations: set[str] = set()
    for place in places:
        text = place.strip()
        named = next(
            (i for i in INDICES.values() if i.name.casefold() == text.casefold()), None
        )
        if named is not None:
            nations.add(named.nation)
        elif _AREA_CODE.match(text.upper()) and nation_of(text) is not None:
            nations.add(str(nation_of(text)))
        elif names_welsh_authority(text):
            nations.add(WALES.nation)
        elif text:
            nations.add(ENGLAND.nation)
    return nations
