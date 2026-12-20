"""Steps shared by the analyses that set reach against a neighbourhood measure.

Reach against deprivation, connectivity and rural and urban neighbourhoods each
place the people a charity helped in 2021 neighbourhoods, choose the area it
serves, and set the people in each band of their measure against the residents
there: deciles of deprivation, fifths of connectivity, or rural-urban classes.
What differs is the measure and the words for it, which each analysis passes in.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import narwhals as nw

from uk_open_data._nations import nation_of, nations_label
from uk_open_data.analyses._answers import (
    AREA,
    HIDDEN,
    LARGE_SHARE_LEFT_OUT,
    number,
    sentence_case,
    values,
)
from uk_open_data.analyses._deprivation import (
    INDICES,
    Area,
    Index,
    KeptIndexError,
    areas_from,
    load_index,
    nations_named,
)
from uk_open_data.analyses._labels import LABELS, said
from uk_open_data.analyses._model import (
    AnalysisInput,
    AnalysisInputError,
    Chart,
    ChartSeries,
    Check,
    Choice,
    Figure,
    InputMode,
    MapLayer,
    MapSpec,
    Option,
    Privacy,
    Role,
    Source,
    Step,
    Table,
)
from uk_open_data.analyses._privacy import (
    LEFT_OUT_NOTE,
    SECOND_COUNT_NOTE,
    LeftOut,
    band_labels,
    cells_to_hide,
    count_band,
    group_hidden,
    hide_totals,
)
from uk_open_data.analyses._steps import (
    ENGLAND_AND_WALES,
    Counted,
    Placed,
    Trail,
    before_rounding,
    catchment_entries,
    find_postcodes,
    matched_codes,
    note_neighbourhood_counts,
    note_placed,
    percent,
    read_neighbourhood_counts,
    use_postcode_table,
    whole_area,
)
from uk_open_data.analyses.sources import kept_copy

ROLES = (
    Role(
        name="postcode",
        description="The home postcode of each person or case, one per row.",
        example="SE13 7VC",
    ),
    Role(
        name="lsoa_code",
        description=(
            "A 2021 Lower layer Super Output Area code, when the data is "
            "already totalled by neighbourhood."
        ),
        example="E01003189",
    ),
    Role(
        name="count",
        description="How many people live in the neighbourhood on that row.",
        example="12",
        amount=True,
    ),
)
INPUT_MODES = (
    InputMode(
        name="postcodes",
        description="One row per person or case, with a home postcode.",
        roles=("postcode",),
    ),
    InputMode(
        name="neighbourhood_counts",
        description="One row per neighbourhood, with a count of people.",
        roles=("lsoa_code", "count"),
        aggregated=True,
    ),
)
CATCHMENT_MIN_SHARE = Option(
    name="catchment_min_share",
    label=LABELS["catchment_min_share"],
    description=(
        "When the area you serve is not given, a local authority "
        "joins it if it holds at least this share of the people "
        "located."
    ),
    default=0.05,
)
# The area served, for a measure that covers England and Wales together.
CATCHMENT_IN_ENGLAND_AND_WALES = Option(
    name="catchment",
    label=LABELS["catchment"],
    description=(
        "The area you serve: a list of local authority names or codes, or "
        "of wider areas such as Kent, in "
        "England and Wales, or 'England', 'Wales' or 'England and "
        "Wales'. Left empty, the analysis uses the local authorities "
        "where most of your people live."
    ),
    default=None,
)


@dataclass(frozen=True)
class Catchment:
    """The area the charity serves, as local authorities or whole nations.

    Attributes:
        lad_codes: The local authorities named or chosen.
        names: The area in words.
        reason: Why it is the area.
        nations: The nations, as letters, when the area is all of them.
    """

    lad_codes: frozenset[str]
    names: tuple[str, ...]
    reason: str
    nations: tuple[str, ...] = ()

    @property
    def whole_country(self) -> bool:
        """Whether the area is all of one or more nations."""
        return bool(self.nations)

    @property
    def label(self) -> str:
        """The catchment in words: the nation's name when it is the whole nation."""
        return ", ".join(self.names)

    def covers(self, lad_code: str) -> bool:
        """Return True when a local authority is in the catchment."""
        return lad_code in self.lad_codes or lad_code[:1] in self.nations


# --- the people ------------------------------------------------------------


def read_people(analysis_input: AnalysisInput, trail: Trail) -> Placed | Counted:
    """Place the people given, or read their counts by neighbourhood."""
    if analysis_input.mode.name == "postcodes":
        return find_postcodes(
            analysis_input.values["postcode"],
            use_postcode_table(analysis_input.options),
            trail,
        )
    return read_neighbourhood_counts(
        analysis_input.values["lsoa_code"], analysis_input.values["count"]
    )


def hide_people_totals(
    given: Placed | Counted,
    located: dict[str, int],
    in_catchment: dict[str, int],
    threshold: int,
) -> LeftOut:
    """Hide the totals that would give away a few people left out."""
    n_located = sum(located.values())
    return hide_totals(
        sum(in_catchment.values()),
        (
            (n_located - sum(in_catchment.values()),),
            (sum(given.counts.values()) - n_located,),
            *given.left_out,
        ),
        threshold,
    )


def note_people(given: Placed | Counted, trail: Trail, privacy: LeftOut) -> None:
    """Write how the people were placed or read."""
    if isinstance(given, Placed):
        note_placed(given, trail, privacy)
    else:
        note_neighbourhood_counts(given, trail, privacy)


def people_by_nation(counts: Mapping[str, int]) -> Counter[str]:
    """People placed in each nation, by the letter of its neighbourhood codes."""
    placed: Counter[str] = Counter()
    for code, n in counts.items():
        nation = nation_of(code)
        if nation is not None:
            placed[nation] += n
    return placed


def read_index(
    index: Index, trail: Trail, used_for: str = ""
) -> tuple[dict[str, Area], str | None]:
    """Read a nation's index as one record per neighbourhood, and cite it.

    The index is read from a copy kept on this machine when there is one, and
    the result then says so: see :func:`note_kept_index`.

    Args:
        used_for: What the index is read for, when it is not deprivation.

    Returns:
        One record per neighbourhood, and the note of the copy kept on this
        machine, or None when the index was downloaded.
    """
    try:
        loaded, note = load_index(index)
    except KeptIndexError as error:
        raise AnalysisInputError(str(error)) from error
    trail.sources.extend(
        replace(source, used_for=used_for) if used_for else source
        for source in index.cite(note)
    )
    return areas_from(loaded), note


def note_kept_index(note: str | None, trail: Trail, index: Index | None = None) -> None:
    """Say in the working that the index was a copy kept on this machine.

    Args:
        index: The index, to name it when a result reads more than one.
    """
    if note is None:
        return
    name = "" if index is None else f"{index.adjective} "
    spared = "nothing was downloaded" if index is None else "it was not downloaded"
    trail.working.append(
        Step(
            title=f"Read the {name}deprivation index kept on this machine",
            detail=(
                f"A copy of the {name}index kept on this machine was used, so "
                f"{spared}. The copy was {note}"
            ),
        )
    )


def note_kept_copies(
    note: str | None,
    kept: list[tuple[Index, str | None]],
    trail: Trail,
    what: str,
) -> None:
    """Say in the working which of the measure and indices were kept copies.

    Args:
        note: The note of the measure's copy kept on this machine, or None.
        kept: Each index read, with the note of its kept copy, or None, as
            :func:`areas_in` gives them.
        what: The measure, such as "connectivity scores".
    """
    if note is not None:
        trail.working.append(
            Step(
                title=f"Read the {what} kept on this machine",
                detail=(
                    f"A copy of the {what} kept on this machine was used, so "
                    f"they were not downloaded. The copy was {note}"
                ),
            )
        )
    for index, index_note in kept:
        note_kept_index(index_note, trail, index)


# --- England and Wales together --------------------------------------------

# What the indices of deprivation are read for, by a measure that covers
# England and Wales together.
NEIGHBOURHOODS_USED_FOR = (
    "The name, local authority and residents of each neighbourhood."
)


def named_area(wanted: Any, covered: str) -> tuple[list[str], tuple[str, ...] | None]:
    """Read the area served, as the option names it, for England and Wales.

    An area outside England and Wales is refused here, before anything is
    fetched.

    Args:
        covered: What the measure is, as an area outside it is told, such as
            "connectivity scores".

    Returns:
        The places named, empty when the option is not given, and the nations
        they name as a whole, or None when they name local authorities.
    """
    if wanted is None:
        return [], None
    entries = catchment_entries(wanted, "'England', 'Wales' or 'England and Wales'")
    return entries, whole_area(entries, ENGLAND_AND_WALES, covered)


def read_measure(
    load: Callable[[], Any],
    kept_note: Callable[[], str | None],
    kept_path: Callable[[], Path | None],
    what: str,
    download: str,
    source: Source,
    trail: Trail,
) -> tuple[nw.DataFrame, str | None]:
    """Load a measure of every neighbourhood, from a kept copy when there is one.

    The measure's source is cited, as a kept copy when it was one.

    Args:
        load: The measure's loader.
        kept_note: Gives the note its kept copy was kept with, or None.
        kept_path: Gives where its kept copy is, or None when there is none.
        what: The measure, such as "connectivity scores".
        download: The call that keeps it again, such as
            "uk_open_data.connectivity.download_connectivity()".
        source: The measure's source.

    Returns:
        The measure, and the note of the copy kept on this machine, or None
        when it was downloaded.

    Raises:
        AnalysisInputError: If the copy kept on this machine cannot be read.
    """
    kept = kept_path() is not None
    try:
        measure, note = nw.from_native(load(), eager_only=True), kept_note()
    except ValueError as error:
        if not kept:
            raise
        msg = (
            f"The {what} kept on this machine could not be read. Fetch them "
            f"again with {download}."
        )
        raise AnalysisInputError(msg) from error
    trail.sources.append(source if note is None else kept_copy(source, note))
    return measure, note


def keep_located(
    counts: dict[str, int],
    areas: dict[str, Area],
    threshold: int,
    input_mode: str,
    one: str,
    what: str,
) -> dict[str, int]:
    """Keep the people placed in a measured neighbourhood of England or Wales.

    Nothing is written yet: see :func:`note_located`.

    Args:
        one: What a measured neighbourhood has, such as "connectivity score".
        what: The measure, such as "connectivity scores".
    """
    located = {code: n for code, n in counts.items() if code in areas and n > 0}
    if sum(located.values()) < threshold:
        codes = (
            " A neighbourhood must be given by its 2021 code, which starts with "
            "E01 or W01."
            if input_mode == "neighbourhood_counts"
            else ""
        )
        raise AnalysisInputError(
            f"Fewer than {threshold} people could be placed in a neighbourhood "
            f"in England or Wales that has a {one}, which is too few to give "
            f"figures that do not point at individuals. The {what} do not "
            f"cover Scotland or Northern Ireland.{codes}"
        )
    return located


def note_located(
    counts: dict[str, int],
    located: dict[str, int],
    privacy: LeftOut,
    trail: Trail,
    one: str,
    what: str,
    measured: str,
) -> None:
    """Write how many people were placed in a measured neighbourhood.

    Args:
        one: What a measured neighbourhood has, such as "connectivity score".
        what: The measure, such as "connectivity scores".
        measured: A sentence on the neighbourhoods the measure covers, such
            as how many there are.
    """
    n_located = sum(located.values())
    total = sum(counts.values())
    outside = sentence_case(privacy.count(total - n_located))
    detail = (
        f"{outside} people live outside England and Wales or in a "
        f"neighbourhood with no {one}."
    )
    if privacy.total(n_located) is not None:
        detail = (
            f"{n_located} people live in a neighbourhood with a {one}. "
            f"{outside} live outside England and Wales or in a neighbourhood "
            f"with no {one}."
        )
    trail.working.append(
        Step(
            title=f"Joined neighbourhoods to their {what}",
            detail=f"{detail} {measured}",
            rows_in=privacy.total(total),
            rows_out=privacy.total(n_located),
        )
    )
    if total - n_located:
        trail.warnings.append(
            f"{outside} people were placed outside England and Wales, or in a "
            f"neighbourhood with no {one} (for example a 2011 code). They are "
            "left out."
        )


def areas_in(
    counts: Mapping[str, int],
    entries: list[str],
    measured: Collection[str],
    trail: Trail,
) -> tuple[dict[str, Area], list[tuple[Index, str | None]]]:
    """Each measured neighbourhood's name, local authority and residents.

    They come from the nations' indices of deprivation, which give the
    residents of every 2021 neighbourhood. Only the nations where people live,
    or that the area served names, are read.

    Args:
        counts: The people in each neighbourhood, by its code.
        entries: The area served, as :func:`named_area` reads it.
        measured: The codes of the neighbourhoods the measure covers.

    Returns:
        One record per measured neighbourhood, and each index read with the
        note of its copy kept on this machine, or None when it was downloaded.
    """
    areas: dict[str, Area] = {}
    kept: list[tuple[Index, str | None]] = []
    for nation in _nations_to_read(counts, entries):
        index = INDICES[nation]
        read, note = read_index(index, trail, NEIGHBOURHOODS_USED_FOR)
        kept.append((index, note))
        areas.update((code, area) for code, area in read.items() if code in measured)
    return areas, kept


def _nations_to_read(counts: Mapping[str, int], entries: list[str]) -> list[str]:
    """The nations whose neighbourhoods are read: where people live, or named."""
    placed = {nation for nation, n in people_by_nation(counts).items() if n}
    wanted = placed | nations_named(entries)
    return [nation for nation in ENGLAND_AND_WALES if nation in wanted]


def catchment_in_england_and_wales(
    located: dict[str, int],
    areas: dict[str, Area],
    entries: list[str],
    whole: tuple[str, ...] | None,
    min_share: float,
    covered: str,
) -> Catchment:
    """Work out the area served, from the option or from where people live.

    Args:
        entries, whole: The option, as :func:`named_area` reads it.
        covered: What the measure is, as an area outside it is told.
    """
    if not entries:
        placed = people_by_nation(located)
        everywhere = tuple(nation for nation in ENGLAND_AND_WALES if placed[nation])
        return worked_out_catchment(located, areas, min_share, everywhere)
    if whole is not None:
        return whole_nations(
            whole, f"You gave the whole of {nations_label(whole)} as the area."
        )
    lad_names = authority_names(areas)
    places = "local authorities in England and Wales"
    chosen = matched_codes(entries, lad_names, ENGLAND_AND_WALES, covered, places)
    return councils(chosen, lad_names, "You gave the area.")


# --- the area served -------------------------------------------------------


def worked_out_catchment(
    located: dict[str, int],
    areas: dict[str, Area],
    min_share: float,
    everywhere: tuple[str, ...],
) -> Catchment:
    """Work out the area served from where people live.

    It is the local authorities that each hold at least ``min_share`` of the
    people located, or all of ``everywhere``, the nations as letters, when
    none does.
    """
    per_authority = people_by_authority(located, areas)
    total = sum(per_authority.values())
    chosen = [lad for lad, n in per_authority.most_common() if n / total >= min_share]
    if not chosen:
        name = nations_label(everywhere)
        return whole_nations(
            everywhere,
            f"No local authority holds as much as {min_share:.0%} of the people "
            f"located, so the whole of {name} is used.",
        )
    return councils(
        chosen,
        authority_names(areas),
        f"Each of these local authorities holds at least {min_share:.0%} of the "
        "people located.",
    )


def whole_nations(nations: tuple[str, ...], reason: str) -> Catchment:
    """The area served as the whole of one or more nations, given as letters."""
    return Catchment(
        lad_codes=frozenset(),
        names=(nations_label(nations),),
        reason=reason,
        nations=nations,
    )


def councils(chosen: list[str], lad_names: Mapping[str, str], reason: str) -> Catchment:
    """The area served as local authorities, given by code, in that order."""
    return Catchment(
        lad_codes=frozenset(chosen),
        names=tuple(lad_names[lad] for lad in chosen),
        reason=reason,
    )


def authority_names(areas: dict[str, Area]) -> dict[str, str]:
    """Return local authority code to name for every authority in the areas."""
    return {area.lad_code: area.lad_name for area in areas.values()}


def people_by_authority(
    located: dict[str, int], areas: dict[str, Area]
) -> Counter[str]:
    """People located in each local authority, by its code."""
    per_authority: Counter[str] = Counter()
    for code, n in located.items():
        per_authority[areas[code].lad_code] += n
    return per_authority


def keep_catchment(
    located: dict[str, int],
    areas: dict[str, Area],
    catchment: Catchment,
    threshold: int,
) -> dict[str, int]:
    """Keep the people who live in the catchment.

    Nothing is written yet: see :func:`note_catchment`.
    """
    kept = {
        code: n for code, n in located.items() if catchment.covers(areas[code].lad_code)
    }
    if sum(kept.values()) < threshold:
        msg = (
            f"Fewer than {threshold} of the people located live in the area "
            f"you serve ({catchment.label}), which is too few to give figures "
            f"that do not point at individuals. Check {said('catchment')}."
        )
        raise AnalysisInputError(msg, option="catchment")
    return kept


def note_catchment(
    located: dict[str, int],
    in_catchment: dict[str, int],
    catchment: Catchment,
    privacy: LeftOut,
    trail: Trail,
    about: str,
) -> None:
    """Write how many of the people located live in the catchment.

    Args:
        about: What the figures for the area are, such as "decile figures".
    """
    n_located = sum(located.values())
    n_inside = sum(in_catchment.values())
    shown = privacy.total(n_located)
    of_the = "of the" if shown is None else f"of the {shown}"
    trail.working.append(
        Step(
            title="Set the area you serve",
            detail=(
                f"Area: {catchment.label}. {catchment.reason} "
                f"{n_inside} {of_the} people located live in it. "
                f"The {about}{_and_the_map(catchment)} cover these people."
            ),
            rows_in=shown,
            rows_out=n_inside,
        )
    )
    if n_inside < n_located:
        trail.warnings.append(
            f"{sentence_case(privacy.count(n_located - n_inside))} people live "
            "outside the area you serve. They are counted in the local "
            f"authority table but not in the {about}. Change "
            f"{said('catchment')} to include them."
        )


def _and_the_map(catchment: Catchment) -> str:
    """Name the map with the figures, when there is one: not for a whole nation."""
    return "" if catchment.whole_country else " and the map"


# --- totals by band --------------------------------------------------------


def people_by_band(
    counts: dict[str, int], bands: Mapping[str, int], size: int
) -> list[int]:
    """Total people by band, band 1 first."""
    totals = [0] * size
    for code, n in counts.items():
        totals[bands[code] - 1] += n
    return totals


def residents_by_band(
    areas: dict[str, Area], bands: Mapping[str, int], catchment: Catchment, size: int
) -> list[float]:
    """Total catchment residents by band, band 1 first."""
    totals = [0.0] * size
    for area in areas.values():
        if catchment.covers(area.lad_code):
            totals[bands[area.code] - 1] += area.residents
    return totals


# --- tables ----------------------------------------------------------------


def per_1000(people: int, residents: float) -> float | None:
    """Return people per 1,000 residents, or None when nobody lives there."""
    return round(1000 * people / residents, 2) if residents else None


def band_table(
    table_id: str,
    title: str,
    column: str,
    labels: Sequence[int | str],
    people: list[int],
    residents: list[float],
    hide: list[bool],
) -> Table:
    """People, residents and reach by band, in the catchment.

    Args:
        column: The column that holds each band's label.
        labels: Each band's label, in order: its number, or its name.
    """
    total = sum(people)
    all_residents = sum(residents)
    rows = [
        {
            column: band,
            "people": None if hidden else n,
            "share_of_people": None if hidden else percent(n, total),
            "residents": round(lived),
            "share_of_residents": percent(lived, all_residents),
            "people_per_1000": None if hidden else per_1000(n, lived),
            "suppressed": hidden,
        }
        for band, n, lived, hidden in zip(labels, people, residents, hide, strict=True)
    ]
    return Table(
        id=table_id,
        title=title,
        columns=(
            column,
            "people",
            "share_of_people",
            "residents",
            "share_of_residents",
            "people_per_1000",
            "suppressed",
        ),
        rows=rows,
    )


def authority_table(
    located: dict[str, int],
    areas: dict[str, Area],
    catchment: Catchment,
    privacy: LeftOut,
    trail: Trail,
    *,
    hide_area: bool = False,
) -> Table:
    """People by local authority, with small authorities grouped together.

    Catchment authorities are always named, and hidden when small. Other
    authorities are named only when they reach the threshold; the rest are
    added into one unnamed row, which is shown as it is because it names no
    place. When the people located are hidden, that row is a few people left
    out of the area, so it is hidden, and so is every share of the total.

    Args:
        hide_area: Hide every row that counts people of the area served, as
            another table of them could otherwise be set against this one, and
            list the local authorities of the area served by name.
    """
    threshold = privacy.threshold
    per_authority = people_by_authority(located, areas)
    lad_names = authority_names(areas)
    total = sum(per_authority.values())
    hide_rest = privacy.total(total) is None
    core = [(per_authority[lad], lad) for lad in catchment.lad_codes]
    if hide_area:
        # By name: in order of count, the rows would rank the counts they hide.
        core.sort(key=lambda item: (lad_names[item[1]], item[1]))
        hide_core = [n > 0 for n, _ in core]
    else:
        core.sort(reverse=True)
        hide_core = cells_to_hide([n for n, _ in core], threshold)
    rest = [
        (n, lad)
        for lad, n in per_authority.most_common()
        if lad not in catchment.lad_codes
    ]
    named = [(n, lad) for n, lad in rest if n >= threshold]
    unnamed = [(n, lad) for n, lad in rest if n < threshold]

    def share(n: int, hidden: bool) -> float | None:
        return None if hidden or hide_rest else percent(n, total)

    def row(n: int, lad: str, hidden: bool, in_area: bool) -> dict[str, Any]:
        return {
            "lad_code": lad,
            "lad_name": lad_names[lad],
            "local_authorities": 1,
            "people": None if hidden else n,
            "share_of_people": share(n, hidden),
            "in_catchment": in_area,
            "suppressed": hidden,
        }

    rows = [
        row(n, lad, hidden, True)
        for (n, lad), hidden in zip(core, hide_core, strict=True)
    ]
    rows += [
        row(n, lad, hide_area and catchment.covers(lad), catchment.covers(lad))
        for n, lad in named
    ]
    if unnamed:
        hide_others = hide_rest or (
            hide_area and any(catchment.covers(lad) for _, lad in unnamed)
        )
        rest_total = sum(n for n, _ in unnamed)
        rows.append(
            {
                "lad_code": None,
                "lad_name": "Other local authorities",
                # Each holds someone, so how many there are could give the
                # number of a few people away.
                "local_authorities": None if hide_others else len(unnamed),
                "people": None if hide_others else rest_total,
                "share_of_people": share(rest_total, hide_others),
                "in_catchment": all(catchment.covers(lad) for _, lad in unnamed),
                "suppressed": hide_others,
            }
        )
    trail.hidden += sum(entry["suppressed"] for entry in rows)
    return Table(
        id="by_local_authority",
        title="People by local authority",
        columns=(
            "lad_code",
            "lad_name",
            "local_authorities",
            "people",
            "share_of_people",
            "in_catchment",
            "suppressed",
        ),
        rows=rows,
    )


def neighbourhood_table(
    in_catchment: dict[str, int],
    areas: dict[str, Area],
    catchment: Catchment,
    threshold: int,
    bands: Mapping[str, int],
    column: str,
    labels: Sequence[int | str],
    title: str,
) -> Table:
    """One row per catchment neighbourhood, with people in bands, for the map.

    Args:
        bands: Each neighbourhood's band of the measure, by its code, from 1.
        column: The column that holds the band's label.
        labels: Each band's label, in order: its number, or its name.
    """
    # Only the catchment is sorted, not all 33,000 neighbourhoods of England.
    kept = [area for area in areas.values() if catchment.covers(area.lad_code)]
    rows = [
        {
            "geography_code": area.code,
            "geography_name": area.name,
            "lad_name": area.lad_name,
            column: labels[bands[area.code] - 1],
            "residents": round(area.residents),
            "people_band": count_band(in_catchment.get(area.code, 0), threshold),
        }
        for area in sorted(kept, key=lambda item: item.code)
    ]
    return Table(
        id="by_neighbourhood",
        title=title,
        headings={"geography_name": "Neighbourhood"},
        columns=(
            "geography_code",
            "geography_name",
            "lad_name",
            column,
            "residents",
            "people_band",
        ),
        rows=rows,
        detail=True,
    )


def people_layer(threshold: int) -> MapLayer:
    """The map layer of people reached, in bands."""
    return MapLayer(
        id="people",
        label="People reached",
        value_column="people_band",
        kind="ordinal",
        note=(
            "The lowest band includes zero, so a neighbourhood with a "
            "few people looks the same as one with none."
        ),
        categories=tuple(band_labels(threshold)),
        about="you",
    )


def band_map(title: str, layer: MapLayer, threshold: int) -> MapSpec:
    """The map of the catchment's neighbourhoods: a band layer and people."""
    return MapSpec(
        title=title,
        geography_type="LSOA",
        geography_year=2021,
        table="by_neighbourhood",
        code_column="geography_code",
        layers=(layer, people_layer(threshold)),
    )


def note_no_map(trail: Trail, catchment: Catchment) -> None:
    """Say why a whole nation has no map."""
    trail.warnings.append(
        "No map was made because the area you serve is the whole of "
        f"{catchment.label}. Name local authorities in {said('catchment')} to get "
        "one."
    )


def band_chart(chart_id: str, title: str, table: str, column: str, note: str) -> Chart:
    """The chart of the shares of people and of residents in each band."""
    return Chart(
        id=chart_id,
        title=title,
        table=table,
        category_column=column,
        series=(
            ChartSeries("share_of_people", "Your people", "percent"),
            ChartSeries("share_of_residents", "Residents of the area", "percent"),
        ),
        note=note,
    )


# --- figures ---------------------------------------------------------------


def people_figures(
    supplied: int,
    located: int,
    people: list[int],
    privacy: LeftOut,
    placed_in: str,
    about: str,
) -> list[Figure]:
    """The people given, placed and in the area served.

    Args:
        placed_in: Where a person placed is, such as "a neighbourhood in
            England".
        about: What the figures by band are, such as "decile figures".
    """
    return [
        privacy.figure("people_supplied", "People in the data you gave", supplied),
        privacy.figure("people_located", f"People placed in {placed_in}", located),
        Figure(
            "people_in_catchment",
            "People who live in the area you serve",
            sum(people),
            "people",
            note=f"The {about} below are about these people.",
        ),
    ]


def band_figures(
    key: str,
    live_in: str,
    among: str,
    people: list[int],
    residents: list[float],
    hide: list[bool],
    positions: tuple[int, ...],
    rest: tuple[int, ...],
    threshold: int,
) -> list[Figure]:
    """The shares of people and residents in some bands, and reach there and elsewhere.

    Args:
        key: The end of the figures' ids, such as "most_deprived_20".
        live_in: The neighbourhoods of those bands, as a person lives in them,
            such as "the 20% most deprived neighbourhoods in England".
        among: The same, as a neighbourhood is among them, such as "the 20%
            most deprived in England".
        positions: The positions of those bands.
        rest: The positions of the other bands.
    """
    hidden = group_hidden(people, hide, positions, threshold)
    lived = sum(residents[position] for position in positions)
    return [
        share_figure(
            f"share_{key}",
            f"Share of your people in the area you serve who live in {live_in}",
            people,
            hide,
            positions,
            threshold,
        ),
        Figure(
            f"catchment_share_{key}",
            f"Share of residents of the area you serve who live in {live_in}",
            percent(lived, sum(residents)),
            "percent",
            note="The comparison for the share of your people.",
            exact=before_rounding(lived, sum(residents)),
        ),
        reach_figure(
            f"reach_per_1000_{key}",
            "People reached per 1,000 residents in the neighbourhoods of the "
            f"area you serve that are among {among}",
            people,
            residents,
            positions,
            hidden,
        ),
        reach_figure(
            "reach_per_1000_elsewhere",
            "People reached per 1,000 residents in the rest of the area you serve",
            people,
            residents,
            rest,
            hidden,
        ),
    ]


def share_figure(
    figure_id: str,
    label: str,
    people: list[int],
    hide: list[bool],
    positions: tuple[int, ...],
    threshold: int,
) -> Figure:
    """A share of the people located, hidden when it would give a cell away."""
    if group_hidden(people, hide, positions, threshold):
        return Figure(
            figure_id,
            label,
            None,
            "percent",
            note="Hidden to protect a small count.",
            suppressed=True,
        )
    part = sum(people[position] for position in positions)
    return Figure(
        figure_id,
        label,
        percent(part, sum(people)),
        "percent",
        exact=before_rounding(part, sum(people)),
    )


def reach_figure(
    figure_id: str,
    label: str,
    people: list[int],
    residents: list[float],
    positions: tuple[int, ...],
    hidden: bool,
) -> Figure:
    """One reach figure for a group of bands."""
    if hidden:
        return Figure(
            figure_id,
            label,
            None,
            "per_1000",
            note="Hidden to protect a small count.",
            suppressed=True,
        )
    lived = sum(residents[position] for position in positions)
    if not lived:
        return Figure(
            figure_id,
            label,
            None,
            "per_1000",
            note="The area you serve has no neighbourhoods of this kind.",
        )
    reached = sum(people[position] for position in positions)
    return Figure(
        figure_id,
        label,
        per_1000(reached, lived),
        "per_1000",
        exact=before_rounding(reached, lived, 1000),
    )


# --- what the person needs to know -----------------------------------------


def reach_answer(
    figures: list[Figure], whole: str | None, key: str, live_in: str, among: str
) -> str:
    """Say whether the charity reaches the neighbourhoods of some bands.

    Args:
        whole: The name of the whole nation or nations served, or None when
            the area served is local authorities.
        key, live_in, among: As for :func:`band_figures`.
    """
    shown = values(figures)
    ours = shown[f"share_{key}"]
    theirs = shown[f"catchment_share_{key}"]
    area = whole or AREA
    if theirs is None:
        return (
            f"The residents of {area} are not known, so your reach cannot be "
            "set against them."
        )
    # The share before rounding, when it is given: the share shown rounds a few
    # residents of a large area to 0.0%.
    exact = {figure.id: figure.exact for figure in figures}
    if theirs == 0 and not exact[f"catchment_share_{key}"]:
        return (
            f"No neighbourhood in {area} is among {among}, so none of your "
            "people there live in one."
        )
    if ours is None:
        return (
            f"Of everyone who lives in {area}, {number(theirs)}% live in "
            f"{live_in}. The share of your people who do is {HIDDEN}."
        ) + left_out(shown)
    verdict = "in line with"
    if ours != theirs:
        verdict = "more than" if ours > theirs else "less than"
    again = whole or "that area"
    return (
        f"Of your people in {area}, {number(ours)}% live in {live_in}. Of "
        f"everyone who lives in {again}, {number(theirs)}% do, so you reach "
        f"those neighbourhoods {verdict} their share."
    ) + left_out(shown)


def area_choices(catchment: Catchment, threshold: int) -> tuple[Choice, Choice]:
    """The choices of the area served and of the smallest count shown."""
    return (
        Choice(
            id="catchment",
            label=LABELS["catchment"],
            value=list(catchment.names),
            reason=catchment.reason,
            option="catchment",
        ),
        Choice(
            id="suppress_below",
            label=LABELS["suppress_below"],
            value=threshold,
            reason="Smaller counts could point at individuals, so they are hidden.",
            option="suppress_below",
        ),
    )


def left_out(shown: dict[str, Any]) -> str:
    """Say how many people the answer leaves out, when it is a large share.

    When the people located are hidden, so that a few people left out cannot
    be worked out, it says nothing.
    """
    if shown["people_located"] is None:
        return ""
    outside = shown["people_located"] - shown["people_in_catchment"]
    if outside < LARGE_SHARE_LEFT_OUT * shown["people_located"]:
        return ""
    return (
        f" {number(outside)} of your people live outside that area and are not "
        "counted in these shares."
    )


def note_hidden(trail: Trail, threshold: int, about: str) -> None:
    """Write which small counts were hidden.

    Args:
        about: A band of the measure, such as "a deprivation decile".
    """
    trail.working.append(
        Step(
            title="Hid small counts",
            detail=(
                f"Counts from 1 to {threshold - 1} for a named place or "
                f"{about}, or of people left out, were hidden, along "
                "with anything that would let them be worked out. "
                f"{trail.hidden} cells or figures were hidden."
            ),
        )
    )


def checks(mode: str, catchment: Catchment) -> tuple[Check, ...]:
    """List what a person must confirm before using the figures."""
    if mode == "postcodes":
        first = Check(
            id="one_row_one_person",
            question="Does each row stand for one person?",
            why=(
                "Every row is counted once. If a person appears on several "
                "rows, for example once per visit, they are counted each time."
            ),
        )
    else:
        first = Check(
            id="counts_are_people",
            question="Does each count stand for people, with nobody counted twice?",
            why="The counts are added up as they are.",
        )
    return (
        first,
        Check(
            id="home_postcode",
            question="Is the location where each person lives?",
            why=(
                "The figures describe the neighbourhoods people live in. A "
                "postcode for a service, school or hostel would mislead."
            ),
        ),
        Check(
            id="period",
            question="Does the data cover the period you are reporting on?",
            why="The analysis cannot tell which dates the rows are from.",
        ),
        Check(
            id="catchment",
            question=f"Is this the area you serve: {catchment.label}?",
            why=(
                "Reach per 1,000 residents is worked out for this area. A "
                "different area gives different figures."
            ),
        ),
    )


def reach_privacy(threshold: int, trail: Trail, about: str) -> Privacy:
    """Summarise how the result protects people.

    Args:
        about: A band of the measure, such as "a deprivation decile".
    """
    return Privacy(
        suppress_below=threshold,
        cells_suppressed=trail.hidden,
        row_level_output=False,
        sent_to_third_parties=tuple(trail.sent),
        notes=(
            "A count is hidden when it is small and is about a named place or "
            f"{about}.",
            SECOND_COUNT_NOTE,
            LEFT_OUT_NOTE,
            "The map shows people in bands, and the lowest band includes zero, "
            "so a neighbourhood with a few people looks the same as one with "
            "none.",
            "The number of people in local authorities that are not named is "
            "shown even when it is small, because it points at no place. When "
            "they are everyone who lives outside the area you serve, it is "
            "hidden like any few people left out.",
        ),
    )
