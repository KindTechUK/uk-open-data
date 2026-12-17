"""Reach against connectivity: are we reaching the least-connected neighbourhoods?

Takes the postcodes of the people a charity helped (or counts already totalled
by neighbourhood), places each in a 2021 Lower layer Super Output Area, and sets
the result against the Department for Transport's connectivity scores: how
easily people there can reach work, education, healthcare, leisure, shops and other
homes by one way of travelling. DfT scores every neighbourhood of England and
Wales on one scale, so a result can cover both nations.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

import narwhals as nw

import uk_open_data
from uk_open_data._nations import nations_label
from uk_open_data.analyses._answers import (
    number,
    sentence_case,
    shown_first,
)
from uk_open_data.analyses._deprivation import (
    INDICES,
    Area,
    Index,
    nations_named,
)
from uk_open_data.analyses._inputs import is_blank
from uk_open_data.analyses._labels import LABELS, said
from uk_open_data.analyses._model import (
    Analysis,
    AnalysisInfo,
    AnalysisInput,
    AnalysisInputError,
    AnalysisResult,
    Chart,
    Check,
    Choice,
    Figure,
    MapLayer,
    MapSpec,
    Option,
    OptionChoice,
    Step,
    Table,
)
from uk_open_data.analyses._need import tied_parts
from uk_open_data.analyses._neighbourhood_reach import (
    CATCHMENT_MIN_SHARE,
    INPUT_MODES,
    ROLES,
    Catchment,
    area_choices,
    authority_names,
    authority_table,
    band_chart,
    band_figures,
    band_map,
    band_table,
    checks,
    councils,
    hide_people_totals,
    keep_catchment,
    neighbourhood_table,
    note_catchment,
    note_hidden,
    note_kept_index,
    note_no_map,
    note_people,
    people_by_band,
    people_by_nation,
    people_figures,
    reach_answer,
    reach_privacy,
    read_index,
    read_people,
    residents_by_band,
    whole_nations,
    worked_out_catchment,
)
from uk_open_data.analyses._privacy import LeftOut, cells_to_hide
from uk_open_data.analyses._steps import (
    ENGLAND_AND_WALES,
    EVERYWHERE,
    POSTCODE_LOOKUP,
    SUPPRESS_BELOW,
    Trail,
    catchment_entries,
    matched_codes,
    note_wider_areas,
    read_min_share,
    read_threshold,
    whole_area,
)
from uk_open_data.analyses.sources import DFT_CONNECTIVITY_2025, kept_copy
from uk_open_data.connectivity import (
    connectivity_path,
    kept_connectivity_note,
    load_connectivity,
)

ANALYSIS_ID = "reach-connectivity"
ANALYSIS_VERSION = "0.1"
KEY_FIGURES = (
    "share_least_connected_20",
    "catchment_share_least_connected_20",
    "reach_per_1000_least_connected_20",
    # These two stand in when a figure above is hidden.
    "people_in_catchment",
    "people_located",
)
FIFTHS = tuple(range(1, 6))
LEAST_CONNECTED = (0,)  # the position of fifth 1
ELSEWHERE = (1, 2, 3, 4)  # the positions of fifths 2 to 5
# The words for a fifth, and for the figures by fifth, and its column.
ONE = "a connectivity fifth"
ABOUT = "figures by fifth"
COLUMN = "connectivity_fifth"
# Each way of travelling the option takes, as DfT's scores name it, with its
# name on a page and how a sentence says it.
MODES = {
    "walking": ("Walking", "on foot"),
    "cycling": ("Cycling", "by bike"),
    "public_transport": ("Public transport", "by public transport"),
    "driving": ("Driving", "by car"),
    "all_modes": ("Every way together", "by any way of travelling"),
}
DEFAULT_MODE = "public_transport"
# The places DfT's overall score measures how easily people can reach.
PURPOSES = (
    "work, education, healthcare, leisure and community places, shops and other homes"
)
# What the connectivity scores are, as an area outside them is told.
COVERED = "connectivity scores"
# What the indices of deprivation are read for here.
NEIGHBOURHOODS_USED_FOR = (
    "The name, local authority and residents of each neighbourhood."
)

INFO = AnalysisInfo(
    id=ANALYSIS_ID,
    title="Reach against connectivity",
    question="Are we reaching people in the least-connected neighbourhoods?",
    summary=(
        "Places the people you helped in their neighbourhoods and shows how "
        "many live in the fifth of neighbourhoods in England and Wales from "
        f"which it is hardest to reach {PURPOSES}, by public transport or "
        "another way of travelling. It also compares "
        "your reach in those neighbourhoods of your area with your reach in "
        "the rest of it."
    ),
    version=ANALYSIS_VERSION,
    roles=ROLES,
    input_modes=INPUT_MODES,
    options=(
        SUPPRESS_BELOW,
        POSTCODE_LOOKUP,
        Option(
            name="mode",
            label=LABELS["mode"],
            description=(
                "The way of travelling the neighbourhoods are scored by. Public "
                "transport is the default, because people without a car depend "
                "on it."
            ),
            default=DEFAULT_MODE,
            choices=tuple(
                OptionChoice(mode, name) for mode, (name, _) in MODES.items()
            ),
        ),
        Option(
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
        ),
        CATCHMENT_MIN_SHARE,
    ),
    coverage=EVERYWHERE,
)


def run(analysis_input: AnalysisInput) -> AnalysisResult:
    """Run the analysis. Use :func:`uk_open_data.analyses.run_analysis` to call it."""
    threshold = read_threshold(analysis_input.options)
    min_share = read_min_share(analysis_input.options)
    mode = _read_mode(analysis_input.options)
    trail = Trail()
    given = read_people(analysis_input, trail)
    wanted = analysis_input.options.get("catchment")
    entries = (
        catchment_entries(wanted, "'England', 'Wales' or 'England and Wales'")
        if wanted is not None
        else []
    )
    # An area outside England and Wales is refused before anything is fetched.
    whole = whole_area(entries, ENGLAND_AND_WALES, COVERED) if entries else None
    scores, kept_scores = _load_scores(mode, trail)
    fifths = _fifths(scores)
    least = sum(1 for fifth in fifths.values() if fifth == 1)
    nations = _nations(given.counts, entries)
    areas, kept = _load_areas(nations, fifths, trail)
    located = _keep_scored(given.counts, areas, threshold, analysis_input.mode.name)
    catchment = _choose_catchment(located, areas, entries, whole, min_share)
    note_wider_areas(trail, wanted, authority_names(areas))
    in_catchment = keep_catchment(located, areas, catchment, threshold)
    # Nothing that counts people is written until the totals that would give
    # away a few people left out are known.
    privacy = hide_people_totals(given, located, in_catchment, threshold)
    note_people(given, trail, privacy)
    _note_kept_scores(kept_scores, trail)
    for index, note in kept:
        note_kept_index(note, trail, index)
    _note_scored(given.counts, located, privacy, trail, len(fifths), least)
    note_catchment(located, in_catchment, catchment, privacy, trail, ABOUT)

    people = people_by_band(in_catchment, fifths, len(FIFTHS))
    residents = residents_by_band(areas, fifths, catchment, len(FIFTHS))
    hide = cells_to_hide(people, threshold, groups=(LEAST_CONNECTED, ELSEWHERE))
    tables = [
        _fifth_table(people, residents, hide, trail, mode),
        authority_table(located, areas, catchment, privacy, trail),
    ]
    map_spec = None
    if catchment.whole_country:
        note_no_map(trail, catchment)
    else:
        tables.append(
            neighbourhood_table(
                in_catchment,
                areas,
                catchment,
                threshold,
                fifths,
                COLUMN,
                "Neighbourhoods in the area you serve: connectivity fifth and "
                "people reached",
            )
        )
        map_spec = _map_spec(threshold, mode)
    figures = _figures(
        given.supplied, sum(located.values()), people, residents, hide, privacy, mode
    )
    trail.hidden += sum(figure.suppressed for figure in figures)
    note_hidden(trail, threshold, ONE)
    return AnalysisResult(
        analysis_id=ANALYSIS_ID,
        analysis_version=ANALYSIS_VERSION,
        package_version=uk_open_data.__version__,
        run_on=date.today().isoformat(),
        input_mode=analysis_input.mode.name,
        figures=tuple(figures),
        tables=tuple(tables),
        map=map_spec,
        working=tuple(trail.working),
        choices=(
            *trail.choices,
            *_choices(mode, least, len(fifths)),
            *area_choices(catchment, threshold),
        ),
        checks=(*checks(analysis_input.mode.name, catchment), _travel_check(mode)),
        caveats=CAVEATS,
        warnings=tuple(trail.warnings),
        sources=tuple(trail.sources),
        privacy=reach_privacy(threshold, trail, ONE),
        charts=(_fifth_chart(mode),),
        answer=reach_answer(
            figures,
            catchment.label if catchment.whole_country else None,
            "least_connected_20",
            _fifth_one(mode),
            _fifth_one(mode),
        ),
        key_figures=shown_first(figures, KEY_FIGURES),
    )


# --- options ---------------------------------------------------------------


def _read_mode(options: dict[str, Any]) -> str:
    """Read the way of travelling the neighbourhoods are scored by."""
    mode = options.get("mode")
    if not isinstance(mode, str) or mode not in MODES:
        msg = f"{said('mode')} must be one of: {', '.join(MODES)}."
        raise AnalysisInputError(msg, option="mode")
    return mode


# --- connectivity ----------------------------------------------------------


def _load_scores(mode: str, trail: Trail) -> tuple[dict[str, float], str | None]:
    """Load the overall score of every neighbourhood DfT scores, for one mode.

    A neighbourhood with no score is left out. The scores are read from a copy
    kept on this machine when there is one (see
    :func:`uk_open_data.connectivity.download_connectivity`).

    Returns:
        The scores, and the note of the copy kept on this machine, or None
        when they were downloaded.
    """
    kept = connectivity_path() is not None
    try:
        scores = nw.from_native(load_connectivity(), eager_only=True)
        note = kept_connectivity_note()
    except ValueError as error:
        if not kept:
            raise
        msg = (
            "The connectivity scores kept on this machine could not be read. "
            "Fetch them again with "
            "uk_open_data.connectivity.download_connectivity()."
        )
        raise AnalysisInputError(msg) from error
    source = replace(
        DFT_CONNECTIVITY_2025,
        used_for=(
            f"The overall score {MODES[mode][1]} of each neighbourhood, ranked "
            "into fifths."
        ),
    )
    trail.sources.append(source if note is None else kept_copy(source, note))
    column = f"{mode}_overall"
    return {
        str(code): float(score)
        for code, score in zip(
            scores["geography_code"].to_list(), scores[column].to_list(), strict=True
        )
        if not is_blank(score)
    }, note


def _note_kept_scores(note: str | None, trail: Trail) -> None:
    """Say in the working that the scores were a copy kept on this machine."""
    if note is None:
        return
    trail.working.append(
        Step(
            title="Read the connectivity scores kept on this machine",
            detail=(
                "A copy of the scores kept on this machine was used, so they "
                f"were not downloaded. The copy was {note}"
            ),
        )
    )


def _fifths(scores: dict[str, float]) -> dict[str, int]:
    """Each neighbourhood's fifth of England and Wales, 1 the least connected.

    Neighbourhoods are ranked by score, lowest first, and cut into five groups
    of as many neighbourhoods. A score shared across a cut takes the lower
    fifth, so neighbourhoods scored the same are in one fifth.
    """
    parts = tied_parts(list(scores.values()), len(FIFTHS))
    return {code: 1 + part for code, part in zip(scores, parts, strict=True)}


def _nations(counts: dict[str, int], entries: list[str]) -> tuple[str, ...]:
    """The nations whose neighbourhoods are read: where people live, or named."""
    placed = {nation for nation, n in people_by_nation(counts).items() if n}
    wanted = placed | nations_named(entries)
    return tuple(nation for nation in ENGLAND_AND_WALES if nation in wanted)


def _load_areas(
    nations: tuple[str, ...], fifths: dict[str, int], trail: Trail
) -> tuple[dict[str, Area], list[tuple[Index, str | None]]]:
    """Each scored neighbourhood's name, local authority and residents.

    They come from the nations' indices of deprivation, which give the
    residents of every 2021 neighbourhood. Only the nations given are read.

    Returns:
        One record per scored neighbourhood, and each index read with the note
        of its copy kept on this machine, or None when it was downloaded.
    """
    areas: dict[str, Area] = {}
    kept: list[tuple[Index, str | None]] = []
    for nation in nations:
        index = INDICES[nation]
        read, note = read_index(index, trail, NEIGHBOURHOODS_USED_FOR)
        kept.append((index, note))
        areas.update((code, area) for code, area in read.items() if code in fifths)
    return areas, kept


def _keep_scored(
    counts: dict[str, int], areas: dict[str, Area], threshold: int, input_mode: str
) -> dict[str, int]:
    """Keep the people placed in a scored neighbourhood of England or Wales.

    Nothing is written yet: see :func:`_note_scored`.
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
            "in England or Wales that has a connectivity score, which is too "
            "few to give figures that do not point at individuals. The scores "
            f"do not cover Scotland or Northern Ireland.{codes}"
        )
    return located


def _note_scored(
    counts: dict[str, int],
    located: dict[str, int],
    privacy: LeftOut,
    trail: Trail,
    scored: int,
    least: int,
) -> None:
    """Write how many people were placed in a scored neighbourhood.

    Args:
        scored: How many neighbourhoods DfT scores.
        least: How many of them are in the least-connected fifth.
    """
    n_located = sum(located.values())
    total = sum(counts.values())
    outside = sentence_case(privacy.count(total - n_located))
    detail = (
        f"{outside} people live outside England and Wales or in a "
        "neighbourhood with no connectivity score."
    )
    if privacy.total(n_located) is not None:
        detail = (
            f"{n_located} people live in a neighbourhood with a connectivity "
            f"score. {outside} live outside England and Wales or in a "
            "neighbourhood with no score."
        )
    trail.working.append(
        Step(
            title="Joined neighbourhoods to their connectivity scores",
            detail=(
                f"{detail} DfT scores {number(scored)} neighbourhoods. "
                f"Ranked by score, the least-connected fifth holds "
                f"{number(least)} of them."
            ),
            rows_in=privacy.total(total),
            rows_out=privacy.total(n_located),
        )
    )
    if total - n_located:
        trail.warnings.append(
            f"{outside} people were placed outside England and Wales, or in a "
            "neighbourhood with no connectivity score (for example a 2011 "
            "code). They are left out."
        )


# --- the area served -------------------------------------------------------


def _choose_catchment(
    located: dict[str, int],
    areas: dict[str, Area],
    entries: list[str],
    whole: tuple[str, ...] | None,
    min_share: float,
) -> Catchment:
    """Work out the area served, from the option or from where people live.

    Args:
        whole: The nations the option names as a whole, if it names any.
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
    chosen = matched_codes(entries, lad_names, ENGLAND_AND_WALES, COVERED, places)
    return councils(chosen, lad_names, "You gave the area.")


# --- tables, chart and map -------------------------------------------------


def _fifth_table(
    people: list[int],
    residents: list[float],
    hide: list[bool],
    trail: Trail,
    mode: str,
) -> Table:
    """People, residents and reach by connectivity fifth, in the catchment."""
    total = sum(people)
    trail.hidden += sum(hide)
    trail.working.append(
        Step(
            title="Counted people and residents by connectivity fifth",
            detail=(
                f"Fifth 1 is {_fifth_one(mode)}, and fifth 5 the best "
                "connected. For each fifth, the people you reached in the area "
                "you serve were set against everyone who lives in its "
                "neighbourhoods of that fifth (mid-2022 population)."
            ),
            rows_in=total,
            rows_out=total,
        )
    )
    return band_table(
        "by_fifth",
        "People and residents by connectivity fifth, in the area you serve",
        COLUMN,
        people,
        residents,
        hide,
    )


def _fifth_chart(mode: str) -> Chart:
    """The chart of people and residents by fifth."""
    return band_chart(
        "people_by_fifth",
        "Your people and residents of the area, by connectivity fifth",
        "by_fifth",
        COLUMN,
        f"Fifth 1 is {_fifth_one(mode)}.",
    )


def _map_spec(threshold: int, mode: str) -> MapSpec:
    """Describe the map of the catchment."""
    return band_map(
        "Connectivity and people reached, by neighbourhood",
        MapLayer(
            id="connectivity",
            label="Connectivity fifth",
            value_column=COLUMN,
            kind="sequential",
            note=f"1 is {_fifth_one(mode)}.",
            categories=FIFTHS,
            emphasis="low",
        ),
        threshold,
    )


# --- figures ---------------------------------------------------------------


def _figures(
    supplied: int,
    located: int,
    people: list[int],
    residents: list[float],
    hide: list[bool],
    privacy: LeftOut,
    mode: str,
) -> list[Figure]:
    """Build the headline figures."""
    return [
        *people_figures(
            supplied,
            located,
            people,
            privacy,
            "a neighbourhood in England or Wales",
            ABOUT,
        ),
        *band_figures(
            "least_connected_20",
            _fifth_one(mode),
            _fifth_one(mode),
            people,
            residents,
            hide,
            LEAST_CONNECTED,
            ELSEWHERE,
            privacy.threshold,
        ),
    ]


def _fifth_one(mode: str) -> str:
    """Fifth 1, the least-connected fifth, in words.

    It says "fifth", not "20%": neighbourhoods with the same score share a
    fifth, so fifth 1 can hold a few more than a fifth of them.
    """
    return (
        "the least-connected fifth of neighbourhoods in England and Wales "
        f"{MODES[mode][1]}"
    )


# --- what the person needs to know -----------------------------------------


CAVEATS = (
    "Connectivity is measured for neighbourhoods, not people. How easily "
    "someone can travel also depends on cost, disability and whether they "
    "have a car.",
    f"The scores are DfT's model of how easily people can reach {PURPOSES}, "
    "from journeys in October to December 2024. They say nothing about "
    "reaching your own service. DfT calls them experimental statistics.",
    "DfT publishes no fifths. This analysis ranks every neighbourhood of "
    "England and Wales by its score and cuts them into fifths, so a fifth "
    "means the same in both nations.",
    "Reach per 1,000 uses all residents of all ages (mid-2022). If you serve "
    "one group, such as older people, the true reach among that group is "
    "higher.",
)


def _choices(mode: str, least: int, scored: int) -> tuple[Choice, ...]:
    """List the choices the analysis made about connectivity.

    Args:
        least: How many neighbourhoods are in the least-connected fifth.
        scored: How many neighbourhoods DfT scores.
    """
    return (
        Choice(
            id="connectivity_measure",
            label=LABELS["mode"],
            value=(
                "DfT transport connectivity metric 2025, overall score "
                f"{MODES[mode][1]}"
            ),
            reason=(
                "The overall score covers every kind of place DfT measures: "
                f"{PURPOSES}."
            ),
            option="mode",
        ),
        Choice(
            id="least_connected",
            label="What counts as least connected",
            value=(
                "Fifth 1: the least-connected fifth of neighbourhoods in England "
                f"and Wales ({number(least)} of {number(scored)})"
            ),
            reason=(
                "It is the same cut as the 20% most deprived neighbourhoods in "
                "reach against deprivation. Neighbourhoods with the same score "
                "are put in the same fifth, the lower one."
            ),
        ),
    )


def _travel_check(mode: str) -> Check:
    """Ask whether the way of travelling fits the people the charity helps."""
    return Check(
        id="travel_mode",
        question=f"Does connectivity {MODES[mode][1]} fit how your people travel?",
        why=(
            "The neighbourhoods are ranked by how well connected they are "
            f"{MODES[mode][1]}. If your people mostly travel another way, choose "
            f"it in {said('mode')}."
        ),
    )


ANALYSIS = Analysis(info=INFO, run=run)
