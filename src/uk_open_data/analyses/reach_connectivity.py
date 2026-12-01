"""Reach against connectivity: are we reaching the least-connected neighbourhoods?

Takes the postcodes of the people a charity helped (or counts already totalled
by neighbourhood), places each in a 2021 Lower layer Super Output Area, and sets
the result against the Department for Transport's connectivity scores: how
easily people there can reach work, education, healthcare, shops and other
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
    AREA,
    HIDDEN,
    number,
    sentence_case,
    shown_first,
    values,
)
from uk_open_data.analyses._deprivation import (
    INDICES,
    Area,
    KeptIndexError,
    areas_from,
    load_index,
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
    ChartSeries,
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
from uk_open_data.analyses._neighbourhood_reach import (
    CATCHMENT_MIN_SHARE,
    INPUT_MODES,
    ROLES,
    Catchment,
    authority_table,
    band_table,
    checks,
    councils,
    hide_people_totals,
    keep_catchment,
    left_out,
    neighbourhood_table,
    note_catchment,
    note_hidden,
    note_kept_index,
    note_people,
    people_by_band,
    people_by_nation,
    people_figures,
    people_layer,
    reach_figure,
    reach_privacy,
    read_people,
    residents_by_band,
    share_figure,
    whole_nations,
    worked_out_catchment,
)
from uk_open_data.analyses._privacy import LeftOut, cells_to_hide, group_hidden
from uk_open_data.analyses._steps import (
    POSTCODE_LOOKUP,
    SUPPRESS_BELOW,
    Trail,
    before_rounding,
    catchment_entries,
    matched_codes,
    percent,
    read_min_share,
    read_threshold,
    whole_area,
)
from uk_open_data.analyses.sources import DFT_CONNECTIVITY_2025
from uk_open_data.connectivity import load_connectivity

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
# The nations DfT scores, as letters.
NATIONS = ("E", "W")
COVERAGE = nations_label(NATIONS)
FIFTHS = tuple(range(1, 6))
LEAST_CONNECTED = (0,)  # the position of fifth 1
ELSEWHERE = (1, 2, 3, 4)  # the positions of fifths 2 to 5
# Each way of travelling the option takes, as DfT's scores name it, and how a
# sentence says it.
MODES = {
    "walking": "on foot",
    "cycling": "by bike",
    "public_transport": "by public transport",
    "driving": "by car",
    "all_modes": "by any way of travelling",
}
DEFAULT_MODE = "public_transport"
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
        "which it is hardest to reach work, education, healthcare and shops, "
        "by public transport or another way of travelling. It also compares "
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
            choices=(
                OptionChoice("walking", "Walking"),
                OptionChoice("cycling", "Cycling"),
                OptionChoice("public_transport", "Public transport"),
                OptionChoice("driving", "Driving"),
                OptionChoice("all_modes", "Every way together"),
            ),
        ),
        Option(
            name="catchment",
            label=LABELS["catchment"],
            description=(
                "The area you serve: a list of local authority names or codes in "
                "England and Wales, or 'England', 'Wales' or 'England and "
                "Wales'. Left empty, the analysis uses the local authorities "
                "where most of your people live."
            ),
            default=None,
        ),
        CATCHMENT_MIN_SHARE,
    ),
    coverage=COVERAGE,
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
    fifths = _fifths(_load_scores(mode, trail))
    nations = _nations(given.counts, entries)
    areas, kept_notes = _load_areas(nations, fifths, trail)
    located = _keep_scored(given.counts, areas, threshold)
    catchment = _choose_catchment(located, areas, entries, min_share)
    in_catchment = keep_catchment(located, areas, catchment, threshold)
    # Nothing that counts people is written until the totals that would give
    # away a few people left out are known.
    privacy = hide_people_totals(given, located, in_catchment, threshold)
    note_people(given, trail, privacy)
    for note in kept_notes:
        note_kept_index(note, trail)
    _note_scored(given.counts, located, privacy, trail, fifths)
    note_catchment(located, in_catchment, catchment, privacy, trail, "figures by fifth")

    people = people_by_band(in_catchment, fifths, len(FIFTHS))
    residents = residents_by_band(areas, fifths, catchment, len(FIFTHS))
    hide = cells_to_hide(people, threshold, groups=(LEAST_CONNECTED, ELSEWHERE))
    tables = [
        _fifth_table(people, residents, hide, trail, mode),
        authority_table(located, areas, catchment, privacy, trail),
    ]
    map_spec = None
    if catchment.whole_country:
        trail.warnings.append(
            "No map was made because the area you serve is the whole of "
            f"{catchment.label}. Name local authorities in {said('catchment')} "
            "to get one."
        )
    else:
        tables.append(
            neighbourhood_table(
                in_catchment,
                areas,
                catchment,
                threshold,
                fifths,
                "connectivity_fifth",
                "Neighbourhoods in the area you serve: connectivity fifth and "
                "people reached",
            )
        )
        map_spec = _map_spec(threshold, mode)
    figures = _figures(
        given.supplied, sum(located.values()), people, residents, hide, privacy, mode
    )
    trail.hidden += sum(figure.suppressed for figure in figures)
    note_hidden(trail, threshold, "a connectivity fifth")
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
        choices=(*trail.choices, *_choices(catchment, threshold, mode, fifths)),
        checks=(*checks(analysis_input.mode.name, catchment), _travel_check(mode)),
        caveats=CAVEATS,
        warnings=tuple(trail.warnings),
        sources=tuple(trail.sources),
        privacy=reach_privacy(threshold, trail, "a connectivity fifth"),
        charts=(_fifth_chart(mode),),
        answer=_answer(figures, catchment, mode),
        key_figures=shown_first(figures, KEY_FIGURES),
    )


# --- options ---------------------------------------------------------------


def _read_mode(options: dict[str, Any]) -> str:
    """Read the way of travelling the neighbourhoods are scored by."""
    mode = options.get("mode")
    if mode not in MODES:
        msg = f"{said('mode')} must be one of: {', '.join(MODES)}."
        raise AnalysisInputError(msg, option="mode")
    return mode


# --- connectivity ----------------------------------------------------------


def _load_scores(mode: str, trail: Trail) -> dict[str, float]:
    """Load the overall score of every neighbourhood DfT scores, for one mode.

    A neighbourhood with no score is left out.
    """
    scores = nw.from_native(load_connectivity(), eager_only=True)
    trail.sources.append(DFT_CONNECTIVITY_2025)
    column = f"{mode}_overall"
    return {
        str(code): float(score)
        for code, score in zip(
            scores["geography_code"].to_list(), scores[column].to_list(), strict=True
        )
        if not is_blank(score)
    }


def _fifths(scores: dict[str, float]) -> dict[str, int]:
    """Each neighbourhood's fifth of England and Wales, 1 the least connected.

    Neighbourhoods are ranked by score, lowest first, and cut into five groups
    of as many neighbourhoods. A score shared across a cut takes the lower
    fifth, so neighbourhoods scored the same are in one fifth.
    """
    ordered = sorted(scores.values())
    first: dict[float, int] = {}
    for position, score in enumerate(ordered):
        first.setdefault(score, position)
    return {
        code: 1 + first[score] * len(FIFTHS) // len(ordered)
        for code, score in scores.items()
    }


def _nations(counts: dict[str, int], entries: list[str]) -> tuple[str, ...]:
    """The nations whose neighbourhoods are read: where people live, or named."""
    placed = {nation for nation, n in people_by_nation(counts).items() if n}
    return tuple(
        nation for nation in NATIONS if nation in placed | nations_named(entries)
    )


def _load_areas(
    nations: tuple[str, ...], fifths: dict[str, int], trail: Trail
) -> tuple[dict[str, Area], list[str | None]]:
    """Each scored neighbourhood's name, local authority and residents.

    They come from the nations' indices of deprivation, which give the
    residents of every 2021 neighbourhood. Only the nations given are read.

    Returns:
        One record per scored neighbourhood, and each index's note of the copy
        kept on this machine, or None when it was downloaded.
    """
    areas: dict[str, Area] = {}
    notes: list[str | None] = []
    for nation in nations:
        index = INDICES[nation]
        try:
            loaded, note = load_index(index)
        except KeptIndexError as error:
            raise AnalysisInputError(str(error)) from error
        notes.append(note)
        trail.sources.extend(
            replace(source, used_for=NEIGHBOURHOODS_USED_FOR)
            for source in index.cite(note)
        )
        areas.update(
            (code, area) for code, area in areas_from(loaded).items() if code in fifths
        )
    return areas, notes


def _keep_scored(
    counts: dict[str, int], areas: dict[str, Area], threshold: int
) -> dict[str, int]:
    """Keep the people placed in a scored neighbourhood of England or Wales.

    Nothing is written yet: see :func:`_note_scored`.
    """
    located = {code: n for code, n in counts.items() if code in areas and n > 0}
    if sum(located.values()) < threshold:
        raise AnalysisInputError(
            f"Fewer than {threshold} people could be placed in a neighbourhood "
            "in England or Wales that has a connectivity score, which is too "
            "few to give figures that do not point at individuals. A "
            "neighbourhood must be given by its 2021 code, which starts with "
            "E01 or W01."
        )
    return located


def _note_scored(
    counts: dict[str, int],
    located: dict[str, int],
    privacy: LeftOut,
    trail: Trail,
    fifths: dict[str, int],
) -> None:
    """Write how many people were placed in a scored neighbourhood."""
    n_located = sum(located.values())
    total = sum(counts.values())
    outside = sentence_case(privacy.count(total - n_located))
    least = sum(1 for fifth in fifths.values() if fifth == 1)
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
                f"{detail} DfT scores {number(len(fifths))} neighbourhoods. "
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
    min_share: float,
) -> Catchment:
    """Work out the area served, from the option or from where people live."""
    if not entries:
        placed = people_by_nation(located)
        everywhere = tuple(nation for nation in NATIONS if placed[nation])
        return worked_out_catchment(located, areas, min_share, everywhere)
    covered = "connectivity scores"
    whole = whole_area(entries, NATIONS, covered)
    if whole is not None:
        return whole_nations(
            whole, f"You gave the whole of {nations_label(whole)} as the area."
        )
    lad_names = {area.lad_code: area.lad_name for area in areas.values()}
    places = "local authorities in England and Wales"
    chosen = matched_codes(entries, lad_names, NATIONS, covered, places)
    return councils(chosen, areas, "You gave the area.")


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
                "Fifth 1 is the least-connected fifth of neighbourhoods in "
                f"England and Wales {MODES[mode]}, and fifth 5 the best "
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
        "connectivity_fifth",
        people,
        residents,
        hide,
    )


def _fifth_chart(mode: str) -> Chart:
    """The chart of people and residents by fifth."""
    return Chart(
        id="people_by_fifth",
        title="Your people and residents of the area, by connectivity fifth",
        table="by_fifth",
        category_column="connectivity_fifth",
        series=(
            ChartSeries("share_of_people", "Your people", "percent"),
            ChartSeries("share_of_residents", "Residents of the area", "percent"),
        ),
        note=(
            "Fifth 1 is the least-connected fifth of neighbourhoods in England "
            f"and Wales {MODES[mode]}."
        ),
    )


def _map_spec(threshold: int, mode: str) -> MapSpec:
    """Describe the map of the catchment."""
    return MapSpec(
        title="Connectivity and people reached, by neighbourhood",
        geography_type="LSOA",
        geography_year=2021,
        table="by_neighbourhood",
        code_column="geography_code",
        layers=(
            MapLayer(
                id="connectivity",
                label="Connectivity fifth",
                value_column="connectivity_fifth",
                kind="sequential",
                note=(
                    "1 is the least-connected fifth of neighbourhoods in England "
                    f"and Wales {MODES[mode]}."
                ),
                categories=FIFTHS,
                emphasis="low",
            ),
            people_layer(threshold),
        ),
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
    threshold = privacy.threshold
    least = f"the 20% least-connected neighbourhoods of England and Wales {MODES[mode]}"
    hidden = group_hidden(people, hide, LEAST_CONNECTED, threshold)
    return [
        *people_figures(
            supplied,
            located,
            people,
            privacy,
            "a neighbourhood in England or Wales",
            "figures by fifth",
        ),
        share_figure(
            "share_least_connected_20",
            f"Share of your people in the area you serve who live in {least}",
            people,
            hide,
            LEAST_CONNECTED,
            threshold,
        ),
        Figure(
            "catchment_share_least_connected_20",
            f"Share of residents of the area you serve who live in {least}",
            percent(residents[0], sum(residents)),
            "percent",
            note="The comparison for the share of your people.",
            exact=before_rounding(residents[0], sum(residents)),
        ),
        reach_figure(
            "reach_per_1000_least_connected_20",
            "People reached per 1,000 residents in the neighbourhoods of the "
            f"area you serve that are among {least}",
            people,
            residents,
            LEAST_CONNECTED,
            hidden,
        ),
        reach_figure(
            "reach_per_1000_elsewhere",
            "People reached per 1,000 residents in the rest of the area you serve",
            people,
            residents,
            ELSEWHERE,
            hidden,
        ),
    ]


# --- what the person needs to know -----------------------------------------


CAVEATS = (
    "Connectivity is measured for neighbourhoods, not people. How easily "
    "someone can travel also depends on cost, disability and whether they "
    "have a car.",
    "The scores are DfT's model of how easily people can reach work, "
    "education, healthcare, shops and other homes, from journeys in October "
    "to December 2024. They say nothing about reaching your own service. DfT "
    "calls them experimental statistics.",
    "DfT publishes no fifths. This analysis ranks every neighbourhood of "
    "England and Wales by its score and cuts them into fifths, so a fifth "
    "means the same in both nations.",
    "Reach per 1,000 uses all residents of all ages (mid-2022). If you serve "
    "one group, such as older people, the true reach among that group is "
    "higher.",
)


def _answer(figures: list[Figure], catchment: Catchment, mode: str) -> str:
    """Say whether the charity reaches the least-connected neighbourhoods."""
    shown = values(figures)
    ours = shown["share_least_connected_20"]
    theirs = shown["catchment_share_least_connected_20"]
    area = catchment.label if catchment.whole_country else AREA
    least = f"the 20% least-connected neighbourhoods of England and Wales {MODES[mode]}"
    if theirs is None:
        return (
            f"The residents of {area} are not known, so your reach cannot be "
            "set against them."
        )
    if theirs == 0:
        return (
            f"No neighbourhood in {area} is among {least}, so none of your "
            "people there live in one."
        )
    if ours is None:
        return (
            f"Of everyone who lives in {area}, {number(theirs)}% live in "
            f"{least}. The share of your people who do is {HIDDEN}."
        ) + left_out(shown)
    verdict = "in line with"
    if ours != theirs:
        verdict = "more than" if ours > theirs else "less than"
    again = catchment.label if catchment.whole_country else "that area"
    return (
        f"Of your people in {area}, {number(ours)}% live in {least}. Of "
        f"everyone who lives in {again}, {number(theirs)}% do, so you reach "
        f"those neighbourhoods {verdict} their share."
    ) + left_out(shown)


def _choices(
    catchment: Catchment, threshold: int, mode: str, fifths: dict[str, int]
) -> tuple[Choice, ...]:
    """List the choices the analysis made."""
    least = sum(1 for fifth in fifths.values() if fifth == 1)
    return (
        Choice(
            id="connectivity_measure",
            label="Measure of connectivity",
            value=(
                f"DfT transport connectivity metric 2025, overall score {MODES[mode]}"
            ),
            reason=(
                "The overall score covers every kind of place DfT measures: "
                "work, education, healthcare, shops and other homes."
            ),
            option="mode",
        ),
        Choice(
            id="least_connected",
            label="What counts as least connected",
            value=(
                "Fifth 1: the least-connected fifth of neighbourhoods in England "
                f"and Wales ({number(least)} of {number(len(fifths))})"
            ),
            reason=(
                "It is the same cut as the 20% most deprived neighbourhoods in "
                "reach against deprivation. Neighbourhoods with the same score "
                "are put in the same fifth, the lower one."
            ),
        ),
        Choice(
            id="catchment",
            label=LABELS["catchment"],
            value=list(catchment.names),
            reason=catchment.reason,
            option="catchment",
        ),
        Choice(
            id="suppress_below",
            label="Smallest count shown",
            value=threshold,
            reason="Smaller counts could point at individuals, so they are hidden.",
            option="suppress_below",
        ),
    )


def _travel_check(mode: str) -> Check:
    """Ask whether the way of travelling fits the people the charity helps."""
    return Check(
        id="travel_mode",
        question=f"Does connectivity {MODES[mode]} fit how your people travel?",
        why=(
            f"The neighbourhoods are ranked by how well connected they are "
            f"{MODES[mode]}. If your people mostly travel another way, choose "
            f"it in {said('mode')}."
        ),
    )


ANALYSIS = Analysis(info=INFO, run=run)
