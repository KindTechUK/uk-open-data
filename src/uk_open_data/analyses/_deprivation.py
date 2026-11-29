"""Each nation's own index of deprivation, as the analyses read it.

Each nation ranks only its own neighbourhoods, so a decile in England and a
decile in Wales are not the same measure. A result reads one nation's index.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

import narwhals as nw

from uk_open_data.analyses._inputs import is_blank
from uk_open_data.analyses._model import Source
from uk_open_data.analyses.sources import (
    IOD_2025,
    WALES_RESIDENTS,
    WIMD_2025,
    kept_copy,
)

# The release of each nation's index that the analyses read.
YEAR = 2025


@dataclass(frozen=True)
class Index:
    """A nation's own index of deprivation.

    Attributes:
        nation: The nation's letter, the first of its area codes.
        name: The nation, as a person names it.
        adjective: The nation as a word before a noun, such as "English".
        a_neighbourhood: "an English neighbourhood", with its article.
        title: The index, as its publisher names it.
        sources: What to cite for it, in order.
    """

    nation: str
    name: str
    adjective: str
    a_neighbourhood: str
    title: str
    sources: tuple[Source, ...]

    def cite(self, note: str | None) -> list[Source]:
        """The sources to cite, as a copy kept on this machine when there is a note."""
        return [s if note is None else kept_copy(s, note) for s in self.sources]


ENGLAND = Index(
    nation="E",
    name="England",
    adjective="English",
    a_neighbourhood="an English neighbourhood",
    title="English Indices of Deprivation 2025",
    sources=(IOD_2025,),
)
WALES = Index(
    nation="W",
    name="Wales",
    adjective="Welsh",
    a_neighbourhood="a Welsh neighbourhood",
    title="Welsh Index of Multiple Deprivation 2025",
    sources=(WIMD_2025, WALES_RESIDENTS),
)
INDICES = {index.nation: index for index in (ENGLAND, WALES)}

# The 22 local authorities of Wales, to tell which nation a council named in
# words is in before any index is loaded.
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
_WELSH_NAMES = frozenset(name.casefold() for name in WELSH_AUTHORITIES)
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


def areas_from(loaded: Any) -> dict[str, Area]:
    """One record per neighbourhood, from an index as ``load_imd`` returns it."""
    frame = nw.from_native(loaded, eager_only=True)
    columns = [frame[name].to_list() for name in _COLUMNS]
    return {
        str(code): Area(
            code=str(code),
            name=str(name),
            lad_code=str(lad_code),
            lad_name=str(lad_name),
            decile=int(decile),
            residents=0.0 if is_blank(residents) else float(residents),
        )
        for code, name, lad_code, lad_name, decile, residents in zip(
            *columns, strict=True
        )
    }


def nations_named(places: Iterable[str]) -> set[str]:
    """The nations a list of places names, as letters.

    A nation's name, a local authority code and the name of a Welsh local
    authority each say which nation they are in. Any other name is taken to
    be in England, where most local authorities are.
    """
    nations: set[str] = set()
    for place in places:
        key = place.strip().casefold()
        named = next((i for i in INDICES.values() if i.name.casefold() == key), None)
        if named is not None:
            nations.add(named.nation)
        elif key[:1] in ("e", "w") and key[1:2].isdigit():
            nations.add(key[:1].upper())
        elif key in _WELSH_NAMES:
            nations.add(WALES.nation)
        elif key:
            nations.add(ENGLAND.nation)
    return nations
