"""Steps that more than one analysis takes.

Reading the options every analysis has, reading the data a person gives, and
placing postcodes. Each step writes what it did to a :class:`Trail`, and none of
them keeps or reports a value from the data.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import cache
from operator import itemgetter
from typing import Any, NamedTuple

import narwhals as nw

from uk_open_data._nations import NATIONS, nations_label
from uk_open_data.analyses._answers import names, sentence_case
from uk_open_data.analyses._ceremonial import SPLIT_COUNCIL, ceremonial_councils
from uk_open_data.analyses._inputs import is_blank, tidy_postcode, to_count
from uk_open_data.analyses._labels import LABELS, said
from uk_open_data.analyses._model import (
    AnalysisInputError,
    Choice,
    Option,
    OptionChoice,
    Source,
    Step,
)
from uk_open_data.analyses._privacy import DEFAULT_SUPPRESS_BELOW, LeftOut, is_small
from uk_open_data.analyses.sources import (
    LIEUTENANCIES_ACT,
    ONS_CODE_HISTORY,
    ONS_LOCAL_AUTHORITY_LOOKUPS,
    POSTCODES_IO,
    installed_postcode_lookup,
)
from uk_open_data.areas import (
    AREA_KINDS,
    CODES_YEAR,
    code_changes,
    current_code,
    local_authorities,
    local_authority_lookup,
)
from uk_open_data.postcodes import (
    PostcodeTableError,
    lookup_postcodes,
    postcode_table_path,
    postcodes_to_geography,
    postcodes_to_local_authority,
    postcodes_to_lsoa,
)

MIN_SUPPRESS_BELOW = 3
LOOKUP_CHOICES = ("auto", "offline", "online")
EVERYWHERE = "England and Wales"
# The first letter of a local authority code in each country.
COUNTRIES = {"england": "E", "wales": "W"}
ENGLAND_AND_WALES = tuple(COUNTRIES.values())
# The whole areas a person can name, and the nations each holds. Scotland and
# Northern Ireland are here so that naming one is told they are not covered.
_WHOLE_AREAS = {
    **{name.casefold(): (letter,) for letter, name in NATIONS.items()},
    EVERYWHERE.casefold(): ENGLAND_AND_WALES,
}
# Other names a wider area goes by, with the name ONS gives it.
ALSO_CALLED = {"Greater London": "London"}
# A county council's name, which names the council rather than the wider area.
_COUNTY_COUNCIL = re.compile(r"\bcounty\s+council\b", re.IGNORECASE)
_COUNCIL = re.compile(r"\bcouncil\b", re.IGNORECASE)
# Words that do not tell one council from another, such as "council" or "the".
# "City of London" keeps its words, or "London" would find it. A name that ends
# in "City", such as ONS's "Aberdeen City", loses it, as "Aberdeen City
# Council" does. So does "City and County", from Swansea's and Cardiff's
# official names.
_NAME_NOISE = re.compile(
    r"\b(?:(?:london |royal |metropolitan |county )?borough(?: council)?(?: of)?"
    r"|(?:city|county|district) council|council|city and county(?: council)?(?: of)?"
    r"|(?:city|county) of(?! london\b)|city$|the)\b"
)

# A latitude and a longitude, in degrees.
Position = tuple[float, float]

NOT_A_COUNT = "a count that is not a whole number of zero or more"

# How to write a local authority so that it is found.
HOW_TO_NAME_A_PLACE = (
    "Write each council's name as the Office for National Statistics does, for "
    "example Lewisham, or give its code, for example E09000023."
)

# How many rows a message points at before it counts the rest.
ROWS_NAMED = 5

SUPPRESS_BELOW = Option(
    name="suppress_below",
    label=LABELS["suppress_below"],
    description=(
        "Counts above zero and below this number are hidden. It cannot "
        f"be set lower than {MIN_SUPPRESS_BELOW}."
    ),
    default=DEFAULT_SUPPRESS_BELOW,
)

POSTCODE_LOOKUP = Option(
    name="postcode_lookup",
    label=LABELS["postcode_lookup"],
    description=(
        "How postcodes are placed in areas. On this machine, a table is "
        "read and no postcode is sent anywhere. Online, the distinct "
        "postcodes are sent to postcodes.io. Left alone, the table is used "
        "when one is installed and postcodes.io otherwise."
    ),
    default="auto",
    choices=(
        OptionChoice("auto", "On this machine when a postcode table is installed"),
        OptionChoice("offline", "On this machine only"),
        OptionChoice("online", "With postcodes.io, an online service"),
    ),
)


CHOSE_ONLINE = (
    "You chose the online service. A postcode table is installed on this "
    f"machine, so nothing needs to be sent: change {said('postcode_lookup')} "
    "to look postcodes up on this machine."
)


@dataclass(frozen=True)
class Level:
    """A size of area that postcodes can be placed in."""

    geography_type: str
    singular: str
    plural: str


NEIGHBOURHOOD = Level("LSOA", "neighbourhood", "neighbourhoods")
LOCAL_AUTHORITY = Level("LAD", "local authority", "local authorities")


def place_key(place: Any) -> str:
    """What a local authority name or code given is matched on.

    Case, punctuation and words that do not tell councils apart do not count,
    so "Cardiff Council" finds Cardiff. A council code from any year stands
    for today's, which the analyses compare places in.
    """
    return name_key(current_code(str(place)))


def name_key(name: str) -> str:
    """Reduce a council or area name to the words that identify it."""
    plain = re.sub(r"[^a-z0-9 ]", " ", name.casefold().replace("&", " and "))
    return " ".join(_NAME_NOISE.sub(" ", " ".join(plain.split())).split())


def places_by_key(names: Mapping[str, str]) -> dict[str, str]:
    """Each local authority's code, by the keys its code and its name give.

    A council's older codes and older names find it too, so Allerdale finds
    Cumberland, which it became part of.

    Args:
        names: Code to name, for every local authority the figures list.
    """
    by_key = {
        place_key(given): code for code, name in names.items() for given in (code, name)
    }
    for change in code_changes():
        today = current_code(change.old_code)
        if today in names:
            by_key.setdefault(place_key(change.old_name), today)
    return by_key


class _Area(NamedTuple):
    """An area of several councils, as a lookup or the Act's table lists it."""

    kind: str
    name: str
    councils: dict[str, str]
    # A ceremonial county has no ONS code.
    code: str | None = None


@dataclass(frozen=True)
class WiderArea:
    """An area of several local authorities, which a person may name.

    Attributes:
        name: The area's name, as ONS gives it, or as the Lieutenancies Act
            1997 names a ceremonial county.
        parts: The areas it is made of, such as Kent's county, police force area
            and ceremonial county.
        code: The ONS code it was found by, such as E10000016 for Kent the
            county; None when it was found by its name.
    """

    name: str
    parts: tuple[_Area, ...]
    code: str | None = None

    @property
    def kinds(self) -> tuple[str, ...]:
        """What it is, such as ``"county"`` and ``"police_force_area"`` for Kent.

        In the order of :data:`WIDER_KINDS`, which says each.
        """
        return tuple(dict.fromkeys(part.kind for part in self.parts))

    @property
    def councils(self) -> dict[str, str]:
        """Its local authorities, code to name, in name order."""
        return _in_name_order(*(part.councils for part in self.parts))


class AlsoNamed(NamedTuple):
    """Larger areas that share a council's name, and the councils they add.

    Attributes:
        said: That the name is read as the council, and what the areas add, as
            for Dorset: "Dorset is read as the council. A police force area and a
            ceremonial county of that name also hold Bournemouth, Christchurch
            and Poole (E23000039)."
        added: The councils the areas add, code to name, in name order.
        has_code: Whether an area that adds them all has an ONS code a person
            can give. Durham's police force area has one, but adds only
            Darlington of the three its ceremonial county does.
    """

    said: str
    added: Mapping[str, str]
    has_code: bool

    @property
    def them(self) -> str:
        """How to say the councils added: "it" for one, else "them"."""
        return "it" if len(self.added) == 1 else "them"

    def advice(self, how: str, held: Collection[str]) -> str:
        """Say how to add the councils, and which of them the figures lack.

        Args:
            how: A sentence that says how to add them.
            held: The codes of the councils the figures hold.
        """
        missing = [name for code, name in self.added.items() if code not in held]
        if not missing:
            return how
        if len(missing) == len(self.added):
            return f"The figures here do not cover {self.them}."
        lacking = names(missing, "or", len(missing))
        return f"{how} The figures here do not cover {lacking}."


# The kinds of wider area, as an answer says each, in the order they are named.
WIDER_KINDS = {
    "region": "region",
    "county": "county",
    "police_force_area": "police force area",
    "combined_authority": "combined authority",
    "ceremonial_county": "ceremonial county",
}


def note_wider_areas(trail: Trail, wanted: Any, held: Collection[str]) -> None:
    """Cite what lists a wider area's councils, and warn of a name read one way.

    The sources are ONS's lookups, and the Lieutenancies Act 1997 for a
    ceremonial county, such as Berkshire. A warning says how a name was read
    when it could be read otherwise, as :func:`how_read` does.

    Args:
        trail: Where the sources and warnings are recorded.
        wanted: The 'catchment' option, once the area served is worked out.
        held: The codes of the councils the figures hold.
    """
    entries = [wanted] if isinstance(wanted, str) else wanted or []
    given = {code for entry in entries for code in codes_named(entry)}
    kinds: set[str] = set()
    for entry in entries:
        note = how_read(entry, given, held)
        if note and note not in trail.warnings:
            trail.warnings.append(note)
        area = wider_area(entry)
        if area is not None:
            kinds.update(area.kinds)
        elif note:
            # A council's name, as Dorset: its note names the areas that share it.
            kinds.update(part.kind for part in _areas_by_name()[place_key(entry)])
    used_for = "Finding the local authorities in a wider area named as the area served."
    if kinds & set(AREA_KINDS):
        trail.cite(ONS_LOCAL_AUTHORITY_LOOKUPS, used_for)
    if "ceremonial_county" in kinds:
        trail.cite(LIEUTENANCIES_ACT, used_for)


def how_read(place: str, given: Collection[str], held: Collection[str]) -> str:
    """Say how a place a person names was read, when it could be read otherwise.

    A name of several areas of different sizes stands for them all, as Kent's
    county, police force area and ceremonial county. A council's name stands for
    the council, though a larger area may share it, as :func:`also_named` says.
    A code names one area, and "Dorset Council" the council, so each is read one
    way.

    Args:
        place: The name or code a person gave.
        given: The codes of every council the person named.
        held: The codes of the councils the figures hold.

    Returns:
        The sentences to show, or empty when the name is read only one way.
    """
    also = also_named(place, given)
    if also is not None:
        them = also.them
        code = "give the area's code or " if also.has_code else ""
        how = f"To include {them}, {code}name {them} too."
        return f"{also.said} {also.advice(how, held)}"
    area = wider_area(place)
    if area is None or not (smaller := parts_note(area)):
        return ""
    return (
        f"{area.name} is read as every area of that name: {kinds_holding(area)}."
        f"{smaller}"
    )


def kinds_holding(area: WiderArea) -> str:
    """Say what an area is and how many councils it holds.

    As "a county, a police force area and a ceremonial county, which together
    hold 13 local authorities" for Kent.
    """
    holds = "together hold" if len(area.kinds) > 1 else "holds"
    return (
        f"{_kinds_said(area.kinds, 'a')}, which {holds} {len(area.councils)} local "
        "authorities"
    )


def parts_note(area: WiderArea) -> str:
    """Say which areas of a name hold fewer of its councils, and their codes.

    Empty when every area of the name holds the same councils, and otherwise
    starts with a space, to follow a sentence.
    """
    groups = _same_councils(
        [part for part in area.parts if len(part.councils) < len(area.councils)]
    )
    if not groups:
        return ""
    held = _clauses(
        groups,
        "the",
        [str(len(parts[0].councils)) for parts in groups],
        after=" of them",
    )
    # A ceremonial county has no code, so only the areas with one are offered.
    coded = [part.kind for parts in groups for part in parts if part.code]
    if not coded:
        return f" {held}."
    return f" {held}. To use {_kinds_said(coded, 'the', 'or')} alone, give its code."


def also_named(place: str, given: Collection[str] = ()) -> AlsoNamed | None:
    """What larger areas share the name of the council a person named, if any.

    Dorset is the council, though Dorset's police force area holds Bournemouth,
    Christchurch and Poole too. None when the place is not a council's name, the
    person said "council", or the areas add no council beyond those given.

    Args:
        place: The name a person gave.
        given: The codes of every council the person named, which need not be
            said to be added.
    """
    key = place_key(place)
    council = _councils_by_key().get(key)
    if council is None or _COUNCIL.search(place):
        return None
    others = {council, *given}
    trimmed = [
        area._replace(councils=_in_name_order(rest))
        for area in _areas_by_name().get(key, [])
        if (rest := {c: n for c, n in area.councils.items() if c not in others})
    ]
    groups = _same_councils(trimmed)
    if not groups:
        return None
    held = _clauses(
        groups,
        "a",
        [
            names(list(parts[0].councils.values()), most=len(parts[0].councils))
            for parts in groups
        ],
        before=" of that name also",
    )
    added = _in_name_order(*(area.councils for area in trimmed))
    read = f"{local_authorities()[council]} is read as the council. {held}."
    if any(
        area.kind == "ceremonial_county" and SPLIT_COUNCIL in area.councils
        for area in trimmed
    ):
        read += (
            f" The ceremonial county holds only part of {added[SPLIT_COUNCIL]}, but "
            "figures are for the whole council."
        )
    return AlsoNamed(
        read,
        added,
        any(area.code and area.councils.keys() == added.keys() for area in trimmed),
    )


def _same_councils(areas: list[_Area]) -> list[list[_Area]]:
    """Group areas that hold the same councils, the fewest councils first."""
    groups: dict[frozenset[str], list[_Area]] = {}
    for area in areas:
        groups.setdefault(frozenset(area.councils), []).append(area)
    return sorted(groups.values(), key=lambda parts: len(parts[0].councils))


def _clauses(
    groups: list[list[_Area]],
    article: str,
    held: list[str],
    before: str = "",
    after: str = "",
) -> str:
    """Say what each group of areas holds, the verb only in the first clause.

    As "The county holds 11 of them (E10000014), and the ceremonial county 13",
    for Hampshire.

    Args:
        groups: The areas, grouped as :func:`_same_councils` groups them.
        article: "the" or "a", before each kind.
        held: What each group holds, as said.
        before: Words before the verb.
        after: Words after what the first group holds.
    """
    clauses: list[str] = []
    for parts, what in zip(groups, held, strict=True):
        kinds = _kinds_said([part.kind for part in parts], article)
        if not clauses:
            verb = "holds" if len(parts) == 1 else "hold"
            kinds, what = f"{kinds}{before} {verb}", f"{what}{after}"
        clauses.append(f"{kinds} {what}{_codes_said(parts)}")
    *most, last = clauses
    return sentence_case(f"{', '.join(most)}, and {last}" if most else last)


def _kinds_said(kinds: Sequence[str], article: str, last: str = "and") -> str:
    """Name kinds of area, as "the county" or "a police force area"."""
    return names([f"{article} {WIDER_KINDS[kind]}" for kind in kinds], last, len(kinds))


def _codes_said(parts: list[_Area]) -> str:
    """The ONS codes of some areas, in brackets, or nothing if they have none."""
    codes = [part.code for part in parts if part.code]
    return f" ({', '.join(codes)})" if codes else ""


def codes_named(place: str) -> tuple[str, ...]:
    """The local authorities a place a person names stands for: none if unknown.

    A council's name or code from any year stands for that council, and a wider
    area's name, such as Kent, for its councils in name order. Every council in
    the UK counts, not only those some figures list.
    """
    code = _councils_by_key().get(place_key(place))
    if code is not None:
        return (code,)
    area = wider_area(place)
    return () if area is None else tuple(area.councils)


def wider_area(place: str) -> WiderArea | None:
    """The wider area a place a person names is, or None if it is none.

    A county council's name, such as Kent County Council, is the county alone,
    without Medway, which Kent's police force also covers.
    """
    area = wider_areas().get(place_key(place))
    if area is None or not _COUNTY_COUNCIL.search(place):
        return area
    county = tuple(part for part in area.parts if part.kind == "county")
    return replace(area, parts=county) if county else area


@cache
def wider_areas() -> dict[str, WiderArea]:
    """Areas of several local authorities, by the words that name them.

    England's regions, the counties, the police force areas, the combined
    authorities and the ceremonial counties. Areas named alike are one, with the
    councils of each, so Kent is the county's districts and Medway, which its
    police force covers, Devon adds Plymouth and Torbay, which its ceremonial
    county holds, and the North East is the region, which holds the combined
    authority. A name that is a council's stays that council's, so North
    Yorkshire is the council, not the police force area that adds York. An
    area's ONS code is that one area, so E10000016 is Kent the county, without
    Medway.
    """
    by_name = _areas_by_name()
    by_code = {
        name_key(area.code): WiderArea(area.name, (area,), area.code)
        for areas in by_name.values()
        for area in areas
        if area.code
    }
    named = _councils_by_key()
    wider = {
        key: WiderArea(areas[0].name, tuple(areas))
        for key, areas in by_name.items()
        if key not in named
    }
    for also, name in ALSO_CALLED.items():
        if name_key(name) in wider:
            wider[name_key(also)] = replace(wider[name_key(name)], name=also)
    return wider | by_code


@cache
def _areas_by_name() -> dict[str, list[_Area]]:
    """The areas of several councils, by the words that name them.

    A name a council has too is here, though :func:`wider_areas` leaves it out,
    so :func:`also_named` can say what else the name holds.
    """
    by_name: dict[str, list[_Area]] = {}
    for area in _areas_of_several():
        by_name.setdefault(name_key(area.name), []).append(area)
    return by_name


def _areas_of_several() -> list[_Area]:
    """Each area of several councils, from ONS's lookups and the Act's table.

    An area of one council is that council, as the City of London is, so it is
    left out.
    """
    looked_up: dict[tuple[str, str], _Area] = {}
    for kind in [kind for kind in WIDER_KINDS if kind in AREA_KINDS]:
        for part in local_authority_lookup(kind):
            area = looked_up.setdefault(
                (kind, part.area_code),
                _Area(kind, part.area_name, {}, part.area_code),
            )
            area.councils[part.lad_code] = part.lad_name
    areas = [
        *looked_up.values(),
        *(
            _Area("ceremonial_county", county, councils)
            for county, councils in ceremonial_councils().items()
        ),
    ]
    return [area for area in areas if len(area.councils) > 1]


def _in_name_order(*parts: Mapping[str, str]) -> dict[str, str]:
    """The councils of one or more areas, code to name, in name order."""
    together = {code: name for part in parts for code, name in part.items()}
    return dict(sorted(together.items(), key=itemgetter(1)))


@cache
def _councils_by_key() -> dict[str, str]:
    """Every council in the UK's code, by the keys its names and codes give."""
    return places_by_key(local_authorities())


def note_moved_codes(trail: Trail, moved: int, what: str) -> None:
    """Say that figures given by older council codes were moved to today's.

    The result cites the council code history once, however many figures
    moved.

    Args:
        trail: Where the step and the source are recorded.
        moved: How many older council codes the figures gave.
        what: What the figures are, such as "need figures".
    """
    if not moved:
        return
    trail.cite(
        ONS_CODE_HISTORY, "Moving figures given by older council codes to today's."
    )
    councils = "1 local authority" if moved == 1 else f"{moved} local authorities"
    trail.working.append(
        Step(
            title=f"Moved the {what} to today's council codes",
            detail=(
                f"The {what} gave {councils} by an older code. They are counted "
                f"under the codes of {CODES_YEAR}, which are today's. Councils "
                "that merged are added up."
            ),
        )
    )


@dataclass
class Trail:
    """What a run records as it goes."""

    working: list[Step] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    sent: list[str] = field(default_factory=list)
    sources: list[Source] = field(default_factory=list)
    choices: list[Choice] = field(default_factory=list)
    hidden: int = 0

    def cite(self, source: Source, used_for: str) -> None:
        """Cite a source once, saying each thing it was used for.

        Args:
            source: The source.
            used_for: What it was used for in this run, as a sentence.
        """
        for position, cited in enumerate(self.sources):
            if cited.id == source.id:
                if used_for not in cited.used_for:
                    both = f"{cited.used_for} {used_for}"
                    self.sources[position] = replace(cited, used_for=both)
                return
        self.sources.append(replace(source, used_for=used_for))


# --- words for counts and rows ---------------------------------------------


def plural(count: int, one: str) -> str:
    """Say a count with its noun: "1 row", "3 rows"."""
    return f"{count} {one}" if count == 1 else f"{count} {one}s"


def where_rows(positions: list[int]) -> str:
    """Say which rows of the data are meant, so a person can find them.

    A position says where a row is and nothing about what it holds. The first
    row of data is row 1, whatever headings sit above it.
    """
    shown = [str(position) for position in positions[:ROWS_NAMED]]
    more = len(positions) - len(shown)
    if more:
        listed = f"rows {', '.join(shown)} and {more} more"
    elif len(shown) == 1:
        listed = f"row {shown[0]}"
    else:
        listed = f"rows {', '.join(shown[:-1])} and {shown[-1]}"
    return f"{listed}, counting from the first row of data"


def which_entries(positions: list[int], given: int, one: str, many: str) -> str:
    """Say which entries of the area served are meant, and what is true of them.

    An entry is pointed at by its place in the list, which says nothing of
    what it holds, so the message never repeats what the person wrote. The
    first entry is number 1.

    Args:
        positions: The places in the list of the entries meant.
        given: How many entries were given.
        one: What is true of one entry, such as "is not one of the local
            authorities in the need figures".
        many: The same, of several, such as "are not local authorities in the
            need figures".
    """
    where = f"in {said('catchment')}"
    if given == 1:
        return f"The entry {where} {one}."
    if len(positions) == given:
        return f"The entries {where} {many}."
    if len(positions) == 1:
        return f"Entry number {positions[0]} of the {given} given {where} {one}."
    shown = [str(position) for position in positions[:ROWS_NAMED]]
    more = len(positions) - len(shown)
    if more:
        listed = f"{', '.join(shown)} and {more} more"
    else:
        listed = f"{', '.join(shown[:-1])} and {shown[-1]}"
    return f"Entries {listed} of the {given} given {where} {many}."


def not_listed(positions: list[int], given: int, places: str) -> str:
    """Say which entries of the area served are not among the places listed.

    Args:
        positions: The places in the list of the entries not found.
        given: How many entries were given.
        places: The places listed, in the plural, such as "local authorities
            in the need figures".
    """
    entries = which_entries(
        positions, given, f"is not one of the {places}", f"are not {places}"
    )
    return f"{entries} {HOW_TO_NAME_A_PLACE}"


def bad_counts(positions: list[int], what: str) -> str:
    """Say which rows hold a count or volume that cannot be added up."""
    return (
        f"{plural(len(positions), 'row')} had {what}: {where_rows(positions)}. "
        "Correct them and run the analysis again."
    )


# --- options ---------------------------------------------------------------


def read_threshold(options: dict[str, Any]) -> int:
    """Read and check the small-count threshold."""
    value = options.get("suppress_below")
    if isinstance(value, bool) or not isinstance(value, int):
        msg = f"{said('suppress_below')} must be a whole number."
        raise AnalysisInputError(msg, option="suppress_below")
    if value < MIN_SUPPRESS_BELOW:
        msg = (
            f"{said('suppress_below')} cannot be lower than "
            f"{MIN_SUPPRESS_BELOW}, so that counts of one or two people are "
            "always hidden."
        )
        raise AnalysisInputError(msg, option="suppress_below")
    return value


def read_min_share(options: dict[str, Any]) -> float:
    """Read and check the share a local authority needs to join the area."""
    value = options.get("catchment_min_share")
    if isinstance(value, bool) or not isinstance(value, int | float):
        msg = f"{said('catchment_min_share')} must be a number."
        raise AnalysisInputError(msg, option="catchment_min_share")
    if not 0 < value <= 1:
        msg = (
            f"{said('catchment_min_share')} must be above 0 and no more "
            "than 1, for example 0.05 for five per cent."
        )
        raise AnalysisInputError(msg, option="catchment_min_share")
    return float(value)


def use_postcode_table(options: dict[str, Any]) -> bool:
    """Decide whether postcodes are looked up in the table on this machine."""
    how = options.get("postcode_lookup")
    if how not in LOOKUP_CHOICES:
        msg = f"{said('postcode_lookup')} must be one of: {', '.join(LOOKUP_CHOICES)}."
        raise AnalysisInputError(msg, option="postcode_lookup")
    if how == "auto":
        return postcode_table_path() is not None
    return how == "offline"


def named_areas(
    wanted: Any,
    names: Mapping[str, str],
    listed_in: str,
    nations: Sequence[str] = ENGLAND_AND_WALES,
) -> tuple[tuple[str, ...], str]:
    """Turn the area a person named into local authority codes.

    Args:
        wanted: The 'catchment' option: a local authority name or code, a
            wider area's name, a list of them, or 'England', 'Wales' or
            'England and Wales'.
        names: Code to name, for every local authority the analysis has figures
            for.
        listed_in: What those figures are, for the message when a name is not
            among them, such as "need figures".
        nations: The nations the figures cover, as letters.

    Returns:
        The codes, sorted, and a label for the area.

    Raises:
        AnalysisInputError: If the option has the wrong shape, names a nation
            the figures do not cover, or names a place the figures do not list.
    """
    entries = catchment_entries(wanted, "'England', 'Wales' or 'England and Wales'")
    whole = whole_area(entries, nations, listed_in)
    if whole is not None:
        codes = sorted(code for code in names if code[:1] in whole)
        return tuple(codes), nations_label(whole)
    places = f"local authorities in the {listed_in}"
    chosen = sorted(matched_codes(entries, names, nations, listed_in, places))
    return tuple(chosen), ", ".join(names[code] for code in chosen)


def catchment_entries(wanted: Any, wholes: str) -> list[str]:
    """The entries of the 'catchment' option, each stripped.

    Args:
        wanted: The option as given.
        wholes: The whole areas it may name, for the message, such as
            "'England' or 'Wales'".

    Raises:
        AnalysisInputError: If it is not a name or code, or a list of them.
    """
    items = [wanted] if isinstance(wanted, str) else wanted
    if (
        not isinstance(items, list | tuple)
        or not items
        or not all(isinstance(item, str) and item.strip() for item in items)
    ):
        msg = (
            f"{said('catchment')} must be a local authority name or code, a "
            f"wider area's name such as Kent, a list of them, or {wholes}."
        )
        raise AnalysisInputError(msg, option="catchment")
    return [item.strip() for item in items]


def nations_named_by(text: str) -> tuple[str, ...] | None:
    """The nations a whole area's name holds, or None if it names none.

    For example ("E", "W") for "England and Wales", or ("S",) for "Scotland".
    """
    return _WHOLE_AREAS.get(text.strip().casefold())


def whole_area(
    entries: Sequence[str], nations: Sequence[str], listed_in: str
) -> tuple[str, ...] | None:
    """The nations of the whole area the entries name, or None if they name none.

    Raises:
        AnalysisInputError: If the figures do not cover one of those nations.
    """
    whole = nations_named_by(entries[0]) if len(entries) == 1 else None
    missing = [nation for nation in whole or () if nation not in nations]
    if missing:
        msg = (
            f"The {listed_in} do not cover {nations_label(missing, 'or')}. "
            f"Name an area in {nations_label(nations, 'or')}."
        )
        raise AnalysisInputError(msg, option="catchment")
    return whole


def matched_codes(
    entries: Sequence[str],
    names: Mapping[str, str],
    nations: Sequence[str],
    listed_in: str,
    places: str,
) -> list[str]:
    """Each entry's local authority codes, in the order given, without repeats.

    An entry is a local authority's name or code, or a wider area's name, such
    as Kent, which stands for those of its local authorities the figures list.
    A council's own name is matched first, so North Yorkshire is the council.

    Args:
        entries: The entries of the area served.
        names: Code to name, for every local authority the figures list.
        nations: The nations the figures cover, as letters.
        listed_in: What the figures are, such as "need figures".
        places: The places the figures list, in the plural, such as "local
            authorities in the need figures".

    Raises:
        AnalysisInputError: Saying what is wrong with each entry not listed.
    """
    by_key = places_by_key(names)
    found = [_codes_for(entry, by_key, names) for entry in entries]
    unknown = [position for position, codes in enumerate(found, start=1) if not codes]
    if unknown:
        msg = _not_found(entries, unknown, nations, listed_in, places)
        raise AnalysisInputError(msg, option="catchment")
    return list(dict.fromkeys(code for codes in found for code in codes))


def _codes_for(
    entry: str, by_key: Mapping[str, str], names: Mapping[str, str]
) -> list[str]:
    """The codes an entry stands for, of those the figures list: none if unknown.

    The figures' own spelling of a council is matched first.
    """
    key = place_key(entry)
    if key in by_key:
        return [by_key[key]]
    return [code for code in codes_named(entry) if code in names]


def _not_found(
    entries: Sequence[str],
    unknown: list[int],
    nations: Sequence[str],
    listed_in: str,
    places: str,
) -> str:
    """Say what is wrong with each entry the figures do not list.

    An entry that is a council or a wider area is spelt right, so it is given
    the reason rather than advice on spelling: it is in a nation the figures do
    not cover, such as Cardiff with figures for England, or the figures leave
    it out.

    Args:
        entries: The entries given.
        unknown: The places in the list of the entries the figures do not list.
        nations: The nations the figures cover, as letters.
        listed_in: What the figures are, such as "need figures".
        places: The places the figures list, in the plural, such as "local
            authorities in the need figures".
    """
    outside: dict[int, str] = {}
    left_out: list[int] = []
    misspelt: list[int] = []
    for position in unknown:
        codes = codes_named(entries[position - 1])
        # A wider area lies in one nation, so its first council says which.
        nation = codes[0][:1] if codes else ""
        if not nation:
            misspelt.append(position)
        elif nation in nations:
            left_out.append(position)
        else:
            outside[position] = nation
    said_wrong = []
    if outside:
        elsewhere = nations_label(outside.values(), "or")
        said_wrong.append(
            _to_leave_out(
                entries,
                list(outside),
                f"in {elsewhere}, which the {listed_in} do not cover",
                f", or name an area in {nations_label(nations, 'or')}",
            )
        )
    if left_out:
        said_wrong.append(
            _to_leave_out(entries, left_out, f"with no figure in the {listed_in}")
        )
    if misspelt:
        said_wrong.append(not_listed(misspelt, len(entries), places))
    return " ".join(said_wrong)


def _to_leave_out(
    entries: Sequence[str], positions: list[int], why: str, advice: str = ""
) -> str:
    """Say which entries are councils or wider areas to leave out, and why.

    Args:
        entries: The entries given.
        positions: The places in the list of those entries.
        why: Why, after "is a council", such as "with no figure in the need
            figures".
        advice: What else to do, after "Leave it out", such as ", or name an
            area in England".
    """
    areas = [wider_area(entries[position - 1]) is not None for position in positions]
    one = "an area" if any(areas) else "a council"
    many = "areas" if all(areas) else "councils or areas" if any(areas) else "councils"
    which = which_entries(
        positions, len(entries), f"is {one} {why}", f"are {many} {why}"
    )
    them = "it" if len(positions) == 1 else "them"
    return f"{which} Leave {them} out{advice}."


# --- reading the input -----------------------------------------------------


@dataclass(frozen=True)
class Placed:
    """Where each row's postcode is, and how many rows could not be placed."""

    codes: list[str | None]
    blank: int
    malformed: int
    not_found: int
    distinct: int
    where: str
    use_table: bool
    level: Level

    @property
    def supplied(self) -> int:
        """The rows given, one per person."""
        return len(self.codes)

    @property
    def usable(self) -> int:
        """The rows with something shaped like a postcode."""
        return self.supplied - self.blank - self.malformed

    @property
    def found(self) -> int:
        """The rows whose postcode was found."""
        return self.usable - self.not_found

    @property
    def counts(self) -> Counter[str]:
        """Rows per area code."""
        return Counter(code for code in self.codes if code is not None)

    @property
    def left_out(self) -> tuple[tuple[int, ...], ...]:
        """The rows left out, from the rows found out to the rows given.

        Ready to follow the groups an analysis leaves out in
        :func:`uk_open_data.analyses._privacy.hide_totals`.
        """
        return (self.not_found,), (self.blank, self.malformed)


def place_postcodes(
    values: list[Any],
    use_table: bool,
    trail: Trail,
    level: Level = NEIGHBOURHOOD,
) -> list[str | None]:
    """Place each row's postcode in an area.

    Args:
        values: The postcode column.
        use_table: Look postcodes up on this machine when True, and with
            postcodes.io when False.
        trail: Where the steps, warnings, sources and choices are recorded.
        level: The size of area to place postcodes in.

    Returns:
        One area code per row, in row order. None where the row has no
        postcode, or one that is malformed or not found.
    """
    placed = find_postcodes(values, use_table, trail, level)
    note_placed(placed, trail)
    return placed.codes


def find_postcodes(
    values: list[Any],
    use_table: bool,
    trail: Trail,
    level: Level = NEIGHBOURHOOD,
) -> Placed:
    """Place each row's postcode in an area, and say nothing yet of the rows.

    The sources, choices and what was sent are recorded. The steps and
    warnings that count rows are left for :func:`note_placed`, so an analysis
    can first decide which totals it may show.

    Args:
        values: The postcode column.
        use_table: Look postcodes up on this machine when True, and with
            postcodes.io when False.
        trail: Where the sources, choices and what was sent are recorded.
        level: The size of area to place postcodes in. A local authority is
            given by today's code, which the analyses compare places in,
            whatever the edition of the postcode lookup.
    """
    tidy, blank, malformed = _tidy_postcode_column(values)
    usable = [postcode for postcode in tidy if postcode is not None]
    distinct = sorted(set(usable))
    lookup = _look_up_on_this_machine if use_table else _look_up_online
    found_for, where = lookup(distinct, trail, level)
    if level == LOCAL_AUTHORITY:
        found_for = {
            postcode: code and current_code(code)
            for postcode, code in found_for.items()
        }
    codes = [None if postcode is None else found_for[postcode] for postcode in tidy]
    found = sum(1 for code in codes if code is not None)
    return Placed(
        codes=codes,
        blank=blank,
        malformed=malformed,
        not_found=len(usable) - found,
        distinct=len(distinct),
        where=where,
        use_table=use_table,
        level=level,
    )


def note_placed(placed: Placed, trail: Trail, privacy: LeftOut | None = None) -> None:
    """Write the steps and warnings that say how many rows were placed.

    Args:
        placed: The rows, as :func:`find_postcodes` placed them.
        trail: Where the steps and warnings are recorded.
        privacy: Which totals may be shown, and how to say a few rows left
            out, when the rows are people. Left out, every count is given.
    """
    trail.working.append(
        _postcode_column_step(
            placed.supplied, placed.blank, placed.malformed, placed.usable, privacy
        )
    )
    count, total = _say(privacy)
    trail.working.append(
        Step(
            title=f"Found the {placed.level.singular} for each postcode",
            detail=(
                f"{placed.distinct} distinct postcodes were looked up "
                f"{placed.where}. {sentence_case(count(placed.not_found))} rows had a "
                "postcode that was not found."
            ),
            rows_in=total(placed.usable),
            rows_out=total(placed.found),
        )
    )
    warn_left_out(
        placed.blank,
        placed.malformed,
        placed.not_found,
        placed.use_table,
        trail,
        privacy,
    )


def locate_postcodes(values: list[Any], trail: Trail) -> list[Position | None]:
    """Find where each row's postcode is, with postcodes.io.

    The distinct postcodes are sent to postcodes.io, and the trail says so.
    To place them on this machine instead, see
    :func:`uk_open_data.analyses._centres.locate_in_neighbourhoods`.

    Args:
        values: The postcode column.
        trail: Where the steps, warnings, sources and choices are recorded.

    Returns:
        Latitude and longitude per row, in row order. None where the row has
        no postcode, or one that is malformed or not found.
    """
    tidy, blank, malformed = read_postcode_column(values, trail)
    usable = [postcode for postcode in tidy if postcode is not None]
    distinct = sorted(set(usable))
    frame = nw.from_native(lookup_postcodes(distinct), eager_only=True)
    found_for = {
        postcode: None
        if is_blank(latitude) or is_blank(longitude)
        else (float(latitude), float(longitude))
        for postcode, latitude, longitude in zip(
            distinct,
            frame["latitude"].to_list(),
            frame["longitude"].to_list(),
            strict=True,
        )
    }
    trail.sources.append(replace(POSTCODES_IO, used_for="Finding where each site is."))
    trail.sent.append(
        f"{len(distinct)} distinct postcodes were sent to postcodes.io to find "
        "where they are. No other column left this machine."
    )
    trail.choices.append(
        Choice(
            id="postcode_lookup",
            label="How postcodes were placed",
            value="postcodes.io, an online service",
            reason=_online_reason(
                "No postcode table is installed on this machine. To send "
                "nothing, install one with `uk-open-data postcodes download` "
                "and keep the centres of neighbourhoods, or give a latitude "
                "and longitude for each row."
            ),
            option="postcode_lookup",
        )
    )
    placed = [None if postcode is None else found_for[postcode] for postcode in tidy]
    found = sum(1 for position in placed if position is not None)
    not_found = len(usable) - found
    trail.working.append(
        Step(
            title="Found where each postcode is",
            detail=(
                f"{len(distinct)} distinct postcodes were looked up with "
                f"postcodes.io. {not_found} rows had a postcode that was not "
                "found."
            ),
            rows_in=len(usable),
            rows_out=found,
        )
    )
    warn_left_out(blank, malformed, not_found, False, trail)
    return placed


def read_postcode_column(
    values: list[Any], trail: Trail
) -> tuple[list[str | None], int, int]:
    """Tidy the postcode column, and stop when no row can be used.

    Returns:
        The tidied postcode of each row, or None where it has none or one that
        is malformed. Then how many rows were blank, and how many malformed.
    """
    tidy, blank, malformed = _tidy_postcode_column(values)
    usable = len(values) - blank - malformed
    trail.working.append(_postcode_column_step(len(values), blank, malformed, usable))
    return tidy, blank, malformed


def _tidy_postcode_column(values: list[Any]) -> tuple[list[str | None], int, int]:
    """Tidy the postcode column, and stop when no row can be used. Write nothing."""
    blank = sum(1 for value in values if is_blank(value))
    tidy = [tidy_postcode(value) for value in values]
    usable = sum(1 for postcode in tidy if postcode is not None)
    if not usable:
        msg = (
            "None of the rows holds something shaped like a UK postcode. "
            "Check that the right column was chosen for postcodes."
        )
        raise AnalysisInputError(msg, role="postcode")
    return tidy, blank, len(values) - blank - usable


def _postcode_column_step(
    supplied: int,
    blank: int,
    malformed: int,
    usable: int,
    privacy: LeftOut | None = None,
) -> Step:
    """The step that says how many rows of the postcode column could be used."""
    count, total = _say(privacy)
    shown = total(supplied)
    rows = f"{sentence_case(count(blank))} rows had"
    if shown is not None:
        rows = f"{shown} rows. {sentence_case(count(blank))} had"
    return Step(
        title="Read the postcode column",
        detail=(
            f"{rows} no postcode and {count(malformed)} held something that is "
            "not shaped like a UK postcode. Those rows were left out and were "
            "not sent anywhere."
        ),
        rows_in=shown,
        rows_out=total(usable),
    )


def _say(
    privacy: LeftOut | None,
) -> tuple[Callable[[int], str], Callable[[int], int | None]]:
    """How to say a count left out, and a total, for a step about rows.

    With no ``privacy`` the rows are not people, so every count is given.
    """
    if privacy is None:
        return str, _as_it_is
    return privacy.count, privacy.total


def _as_it_is(count: int) -> int | None:
    """A total as it is, for a step that hides none."""
    return count


def _look_up_on_this_machine(
    postcodes: list[str], trail: Trail, level: Level
) -> tuple[dict[str, str | None], str]:
    """Look postcodes up in the installed table. Nothing is sent anywhere."""
    try:
        if level == LOCAL_AUTHORITY:
            codes = postcodes_to_local_authority(postcodes)
        else:
            codes = postcodes_to_lsoa(postcodes)
        source = installed_postcode_lookup()
    except PostcodeTableError as error:
        raise AnalysisInputError(str(error)) from error
    edition = source.edition
    trail.sources.append(replace(source, used_for=_used_for(level)))
    trail.choices.append(
        Choice(
            id="postcode_lookup",
            label="How postcodes were placed",
            value=f"On this machine, from the ONS postcode lookup ({edition})",
            reason="A postcode table is installed, so no postcode was sent out.",
            option="postcode_lookup",
        )
    )
    where = f"on this machine, in the ONS postcode lookup ({edition})"
    return dict(zip(postcodes, codes, strict=True)), where


def _look_up_online(
    postcodes: list[str], trail: Trail, level: Level
) -> tuple[dict[str, str | None], str]:
    """Look postcodes up with postcodes.io, and record that they were sent."""
    looked_up = postcodes_to_geography(postcodes, level.geography_type)
    codes = nw.from_native(looked_up, eager_only=True)["geography_code"].to_list()
    trail.sources.append(replace(POSTCODES_IO, used_for=_used_for(level)))
    trail.sent.append(
        f"{len(postcodes)} distinct postcodes were sent to postcodes.io to find "
        f"their {level.plural}. No other column left this machine."
    )
    trail.choices.append(
        Choice(
            id="postcode_lookup",
            label="How postcodes were placed",
            value="postcodes.io, an online service",
            reason=_online_reason(
                "No postcode table is installed on this machine. Install one "
                "with `uk-open-data postcodes download` to keep postcodes here."
            ),
            option="postcode_lookup",
        )
    )
    found = {
        postcode: None if is_blank(code) else str(code)
        for postcode, code in zip(postcodes, codes, strict=True)
    }
    return found, "with postcodes.io"


def _online_reason(without_a_table: str) -> str:
    """Say why postcodes went to the online service.

    With a table installed, 'auto' would have used it, so the person chose
    the online service.

    Args:
        without_a_table: The reason to give when no table is installed.
    """
    if postcode_table_path() is None:
        return without_a_table
    return CHOSE_ONLINE


def _used_for(level: Level) -> str:
    """Say what a postcode source was used for."""
    return f"Finding the {level.singular} each postcode is in."


def warn_left_out(
    blank: int,
    malformed: int,
    not_found: int,
    use_table: bool,
    trail: Trail,
    privacy: LeftOut | None = None,
) -> None:
    """Add a warning for each kind of row that could not be used.

    With ``privacy``, the rows are people, and a few of them are not counted
    exactly.
    """

    def rows(count: int) -> str:
        if privacy is None or not is_small(count, privacy.threshold):
            return plural(count, "row")
        return sentence_case(f"{privacy.count(count)} rows")

    if blank:
        trail.warnings.append(f"{rows(blank)} had no postcode.")
    if malformed:
        trail.warnings.append(
            f"{rows(malformed)} held something that is not shaped like a UK postcode."
        )
    if not_found and use_table:
        trail.warnings.append(
            f"{rows(not_found)} had a postcode that was not found. "
            "It may be mistyped, or outside England and Wales."
        )
    elif not_found:
        trail.warnings.append(
            f"{rows(not_found)} had a postcode that was not found. "
            "It may be mistyped or no longer in use."
        )


@dataclass(frozen=True)
class Counted:
    """Counts given by neighbourhood, as they were read."""

    counts: Counter[str]
    rows: int
    blank: int
    # Every person counted has a neighbourhood, so none is left out before the
    # neighbourhoods are joined to an index.
    left_out: tuple[tuple[int, ...], ...] = ()

    @property
    def supplied(self) -> int:
        """The people in the rows that have a code."""
        return sum(self.counts.values())


def read_neighbourhood_counts(codes: list[Any], counts: list[Any]) -> Counted:
    """Total the counts given for each neighbourhood code.

    Nothing is written yet: see :func:`note_neighbourhood_counts`.
    """
    totals: Counter[str] = Counter()
    blank = 0
    bad: list[int] = []
    for row, (code, raw) in enumerate(zip(codes, counts, strict=True), start=1):
        count = to_count(raw)
        if is_blank(code):
            blank += 1
        elif count is None:
            bad.append(row)
        else:
            totals[str(code).strip().upper()] += count
    if bad:
        raise AnalysisInputError(bad_counts(bad, NOT_A_COUNT), role="count")
    return Counted(totals, len(codes), blank)


def note_neighbourhood_counts(counted: Counted, trail: Trail, privacy: LeftOut) -> None:
    """Write how the counts by neighbourhood were read."""
    if counted.blank:
        trail.warnings.append(
            f"{plural(counted.blank, 'row')} had no neighbourhood code."
        )
    people = ""
    if privacy.total(counted.supplied) is not None:
        people = f" and {counted.supplied} people"
    trail.working.append(
        Step(
            title="Read the neighbourhood counts",
            detail=(
                f"{counted.rows} rows covering {len(counted.counts)} "
                f"neighbourhoods{people}. {counted.blank} rows had no code and "
                "were left out."
            ),
            rows_in=counted.rows,
            rows_out=counted.rows - counted.blank,
        )
    )


# --- sums ------------------------------------------------------------------


def percent(part: float, whole: float) -> float | None:
    """Return a percentage to one decimal place, or None when there is no whole."""
    return round(100 * part / whole, 1) if whole else None


def before_rounding(part: float, whole: float, per: float = 100) -> float | None:
    """Return a share or a rate as it was before rounding, for a figure's ``exact``.

    Give it only for a figure that is shown. A figure hidden to protect a
    small count has no exact value either.
    """
    return per * part / whole if whole else None
