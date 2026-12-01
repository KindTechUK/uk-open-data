"""Steps shared by the analyses that set reach against a neighbourhood measure.

Reach against deprivation and reach against connectivity each place the people
a charity helped in 2021 neighbourhoods, choose the area it serves, and set the
people in each band of their measure against the residents there: deciles of
deprivation, or fifths of connectivity. What differs is the measure and the
words for it, which each analysis passes in.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from uk_open_data._nations import nation_of, nations_label
from uk_open_data.analyses._answers import number, sentence_case
from uk_open_data.analyses._deprivation import Area
from uk_open_data.analyses._labels import LABELS, said
from uk_open_data.analyses._model import (
    AnalysisInput,
    AnalysisInputError,
    Check,
    Figure,
    InputMode,
    MapLayer,
    Option,
    Privacy,
    Role,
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
    Counted,
    Placed,
    Trail,
    before_rounding,
    find_postcodes,
    note_neighbourhood_counts,
    note_placed,
    percent,
    read_neighbourhood_counts,
    use_postcode_table,
)

# When this share of the people located live outside the area, the answer says so.
LARGE_SHARE_OUTSIDE = 0.2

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


def note_kept_index(note: str | None, trail: Trail) -> None:
    """Say in the working that the index was a copy kept on this machine."""
    if note is None:
        return
    trail.working.append(
        Step(
            title="Read the deprivation index kept on this machine",
            detail=(
                "A copy of the index kept on this machine was used, so "
                f"nothing was downloaded. The copy was {note}"
            ),
        )
    )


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
    per_authority: Counter[str] = Counter()
    for code, n in located.items():
        per_authority[areas[code].lad_code] += n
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
        areas,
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


def councils(chosen: list[str], areas: dict[str, Area], reason: str) -> Catchment:
    """The area served as local authorities, given by code, in that order."""
    lad_names = authority_names(areas)
    return Catchment(
        lad_codes=frozenset(chosen),
        names=tuple(lad_names[lad] for lad in chosen),
        reason=reason,
    )


def authority_names(areas: dict[str, Area]) -> dict[str, str]:
    """Return local authority code to name for every authority in the areas."""
    return {area.lad_code: area.lad_name for area in areas.values()}


def inside(area: Area, catchment: Catchment) -> bool:
    """Return True when a neighbourhood is in the catchment."""
    return _in(area.lad_code, catchment)


def _in(lad_code: str, catchment: Catchment) -> bool:
    """Return True when a local authority is in the catchment."""
    return lad_code in catchment.lad_codes or lad_code[:1] in catchment.nations


def keep_catchment(
    located: dict[str, int],
    areas: dict[str, Area],
    catchment: Catchment,
    threshold: int,
) -> dict[str, int]:
    """Keep the people who live in the catchment.

    Nothing is written yet: see :func:`note_catchment`.
    """
    kept = {code: n for code, n in located.items() if inside(areas[code], catchment)}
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
                f"The {about} and the map cover these people."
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
        if inside(area, catchment):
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
    people: list[int],
    residents: list[float],
    hide: list[bool],
) -> Table:
    """People, residents and reach by band, in the catchment.

    Args:
        column: The column that holds each band's number, from 1.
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
        for band, n, lived, hidden in zip(
            range(1, len(people) + 1), people, residents, hide, strict=True
        )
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
) -> Table:
    """People by local authority, with small authorities grouped together.

    Catchment authorities are always named, and hidden when small. Other
    authorities are named only when they reach the threshold; the rest are
    added into one unnamed row, which is shown as it is because it names no
    place. When the people located are hidden, that row is a few people left
    out of the area, so it is hidden, and so is every share of the total.
    """
    threshold = privacy.threshold
    per_authority: Counter[str] = Counter()
    for code, n in located.items():
        per_authority[areas[code].lad_code] += n
    lad_names = authority_names(areas)
    total = sum(per_authority.values())
    hide_rest = privacy.total(total) is None
    core = sorted(
        ((per_authority[lad], lad) for lad in catchment.lad_codes), reverse=True
    )
    hide_core = cells_to_hide([n for n, _ in core], threshold)
    trail.hidden += sum(hide_core)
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
    rows += [row(n, lad, False, _in(lad, catchment)) for n, lad in named]
    if unnamed:
        trail.hidden += hide_rest
        rest_total = sum(n for n, _ in unnamed)
        rows.append(
            {
                "lad_code": None,
                "lad_name": "Other local authorities",
                # Each holds someone, so how many there are could give the
                # number of a few people away.
                "local_authorities": None if hide_rest else len(unnamed),
                "people": None if hide_rest else rest_total,
                "share_of_people": share(rest_total, hide_rest),
                "in_catchment": all(_in(lad, catchment) for _, lad in unnamed),
                "suppressed": hide_rest,
            }
        )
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
    title: str,
) -> Table:
    """One row per catchment neighbourhood, with people in bands, for the map.

    Args:
        bands: Each neighbourhood's band of the measure, by its code.
        column: The column that holds the band.
    """
    # Only the catchment is sorted, not all 33,000 neighbourhoods of England.
    kept = [area for area in areas.values() if inside(area, catchment)]
    rows = [
        {
            "geography_code": area.code,
            "geography_name": area.name,
            "lad_name": area.lad_name,
            column: bands[area.code],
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


def left_out(shown: dict[str, Any]) -> str:
    """Say how many people the answer leaves out, when it is a large share.

    When the people located are hidden, so that a few people left out cannot
    be worked out, it says nothing.
    """
    if shown["people_located"] is None:
        return ""
    outside = shown["people_located"] - shown["people_in_catchment"]
    if outside < LARGE_SHARE_OUTSIDE * shown["people_located"]:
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
