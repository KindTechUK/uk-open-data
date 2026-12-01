"""Reach against deprivation: are we reaching the most deprived neighbourhoods?

Takes the postcodes of the people a charity helped (or counts already totalled
by neighbourhood), places each in a 2021 Lower layer Super Output Area, and sets
the result against the nation's own index of deprivation: the English
Indices of Deprivation 2025, or the Welsh Index of Multiple Deprivation 2025.
Each nation ranks only its own neighbourhoods, so a result covers one nation.
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any

import uk_open_data
from uk_open_data.analyses._answers import (
    AREA,
    HIDDEN,
    number,
    sentence_case,
    shown_first,
    values,
)
from uk_open_data.analyses._deprivation import (
    COVERAGE,
    ENGLAND,
    INDICES,
    WALES,
    YEAR,
    Area,
    Index,
    KeptIndexError,
    areas_from,
    load_index,
    nations_named,
)
from uk_open_data.analyses._labels import LABELS, said
from uk_open_data.analyses._model import (
    Analysis,
    AnalysisInfo,
    AnalysisInput,
    AnalysisInputError,
    AnalysisResult,
    Chart,
    ChartSeries,
    Choice,
    Figure,
    MapLayer,
    MapSpec,
    Option,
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

ANALYSIS_ID = "reach-deprivation"
# 0.2 read Wales against its own index. 0.3 gives local authorities by today's
# codes, so the same data can give another result.
ANALYSIS_VERSION = "0.3"
KEY_FIGURES = (
    "share_most_deprived_20",
    "catchment_share_most_deprived_20",
    "reach_per_1000_most_deprived_20",
    # These two stand in when a figure above is hidden.
    "people_in_catchment",
    "people_located",
)
DECILES = tuple(range(1, 11))
MOST_DEPRIVED = (0, 1)  # positions of deciles 1 and 2
ELSEWHERE = tuple(range(2, 10))  # positions of deciles 3 to 10

INFO = AnalysisInfo(
    id=ANALYSIS_ID,
    title="Reach against deprivation",
    question="Are we reaching people in the most deprived neighbourhoods?",
    summary=(
        "Places the people you helped in their neighbourhoods and shows how "
        "many live in the most deprived parts of England, or of Wales. It also "
        "compares "
        "your reach in the most deprived neighbourhoods of your area with your "
        "reach in the rest of it."
    ),
    version=ANALYSIS_VERSION,
    roles=ROLES,
    input_modes=INPUT_MODES,
    options=(
        SUPPRESS_BELOW,
        POSTCODE_LOOKUP,
        Option(
            name="catchment",
            label=LABELS["catchment"],
            description=(
                "The area you serve: a list of local authority names or codes, "
                "or 'England' or 'Wales'. Left empty, the analysis uses the local "
                "authorities where most of your people live. The area is in one "
                "nation, because each nation has its own index."
            ),
            default=None,
        ),
        CATCHMENT_MIN_SHARE,
    ),
    coverage=COVERAGE,
)


def _caveats(index: Index) -> tuple[str, ...]:
    """What the figures cannot say, for the nation the result covers."""
    return (
        "Deprivation is measured for neighbourhoods, not people. Someone who "
        "lives in a deprived neighbourhood is not necessarily deprived, and the "
        "reverse.",
        f"Deciles rank neighbourhoods within {index.name} only. They cannot be "
        f"compared with the indices for {index.others}.",
        "Reach per 1,000 uses all residents of all ages. If you serve one "
        "group, such as older people, the true reach among that group is higher.",
    )


def _decile_chart(index: Index) -> Chart:
    """The chart of people and residents by decile, in the nation's words."""
    return Chart(
        id="people_by_decile",
        title="Your people and residents of the area, by deprivation decile",
        table="by_decile",
        category_column="imd_decile",
        series=(
            ChartSeries("share_of_people", "Your people", "percent"),
            ChartSeries("share_of_residents", "Residents of the area", "percent"),
        ),
        note=f"Decile 1 is the most deprived tenth of neighbourhoods in {index.name}.",
    )


def run(analysis_input: AnalysisInput) -> AnalysisResult:
    """Run the analysis. Use :func:`uk_open_data.analyses.run_analysis` to call it."""
    threshold = read_threshold(analysis_input.options)
    min_share = read_min_share(analysis_input.options)
    trail = Trail()
    given = read_people(analysis_input, trail)
    wanted = analysis_input.options.get("catchment")
    index = _choose_index(wanted, given.counts)
    areas, kept_note = _load_areas(index, trail)
    located = _keep_in_index(given.counts, areas, threshold, index)
    catchment = _choose_catchment(located, areas, wanted, min_share, index)
    in_catchment = keep_catchment(located, areas, catchment, threshold)
    # Nothing that counts people is written until the totals that would give
    # away a few people left out are known.
    privacy = hide_people_totals(given, located, in_catchment, threshold)
    note_people(given, trail, privacy)
    note_kept_index(kept_note, trail)
    _note_in_index(given.counts, located, privacy, trail, index, threshold)
    note_catchment(located, in_catchment, catchment, privacy, trail, "decile figures")

    deciles = {code: area.decile for code, area in areas.items()}
    people = people_by_band(in_catchment, deciles, len(DECILES))
    residents = residents_by_band(areas, deciles, catchment, len(DECILES))
    hide = cells_to_hide(people, threshold, groups=(MOST_DEPRIVED, ELSEWHERE))
    tables = [
        _decile_table(people, residents, hide, trail, index),
        authority_table(located, areas, catchment, privacy, trail),
    ]
    map_spec = None
    if catchment.whole_country:
        trail.warnings.append(
            "No map was made because the area you serve is the whole of "
            f"{index.name}. Name local authorities in {said('catchment')} to get "
            "one."
        )
    else:
        tables.append(
            neighbourhood_table(
                in_catchment,
                areas,
                catchment,
                threshold,
                deciles,
                "imd_decile",
                "Neighbourhoods in the area you serve: deprivation decile and "
                "people reached",
            )
        )
        map_spec = _map_spec(threshold, index)
    figures = _figures(
        given.supplied, sum(located.values()), people, residents, hide, privacy, index
    )
    trail.hidden += sum(figure.suppressed for figure in figures)
    note_hidden(trail, threshold, "a deprivation decile")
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
        choices=(*trail.choices, *_choices(catchment, threshold, index)),
        checks=checks(analysis_input.mode.name, catchment),
        caveats=_caveats(index),
        warnings=tuple(trail.warnings),
        sources=tuple(trail.sources),
        privacy=reach_privacy(threshold, trail, "a deprivation decile"),
        charts=(_decile_chart(index),),
        answer=_answer(figures, catchment.whole_country, index),
        key_figures=shown_first(figures, KEY_FIGURES),
    )


# --- options ---------------------------------------------------------------


# --- deprivation -----------------------------------------------------------


def _choose_index(wanted: Any, counts: Counter[str]) -> Index:
    """Choose the nation whose index the result reads.

    It is the nation of the area served, when the area names places. Otherwise
    it is the nation where most people were placed: England when as many are
    in Wales.

    Raises:
        AnalysisInputError: If the area served names places in both nations.
    """
    items = [wanted] if isinstance(wanted, str) else wanted
    named = set()
    if isinstance(items, list | tuple):
        # A place in a nation with no index, such as Scotland, chooses none.
        named = nations_named(item for item in items if isinstance(item, str))
        named &= INDICES.keys()
    if len(named) > 1:
        msg = (
            f"{said('catchment')} names places in England and in Wales. Each "
            "nation has its own index of deprivation, so name places in one "
            "nation and run the analysis again for the other."
        )
        raise AnalysisInputError(msg, option="catchment")
    if named:
        return INDICES[named.pop()]
    placed = people_by_nation(counts)
    return WALES if placed[WALES.nation] > placed[ENGLAND.nation] else ENGLAND


def _load_areas(index: Index, trail: Trail) -> tuple[dict[str, Area], str | None]:
    """Load a nation's index as one record per neighbourhood.

    The index is read from a copy kept on this machine when there is one (see
    :func:`uk_open_data.imd.keep_imd`), and the result then says so.

    Returns:
        One record per neighbourhood, and the note of the copy kept on this
        machine, or None when the index was downloaded. The working says so
        later, with ``note_kept_index``, after the rows that were read.
    """
    try:
        loaded, note = load_index(index)
    except KeptIndexError as error:
        raise AnalysisInputError(str(error)) from error
    trail.sources.extend(index.cite(note))
    return areas_from(loaded), note


def _keep_in_index(
    counts: Counter[str], areas: dict[str, Area], threshold: int, index: Index
) -> dict[str, int]:
    """Keep the people placed in a neighbourhood the index covers.

    Nothing is written yet: see :func:`_note_in_index`.
    """
    located = {code: n for code, n in counts.items() if code in areas and n > 0}
    n_located = sum(located.values())
    if n_located < threshold:
        outside = sum(counts.values()) - n_located
        elsewhere = _in_other_nations(counts, index)
        raise AnalysisInputError(
            _too_few_placed(outside, sum(elsewhere.values()), threshold, index)
            + _run_again(elsewhere, threshold)
        )
    return located


def _in_other_nations(counts: Counter[str], index: Index) -> Counter[str]:
    """People placed in each nation other than the one the index covers."""
    placed = people_by_nation(counts)
    del placed[index.nation]
    return placed


def _run_again(elsewhere: Counter[str], threshold: int) -> str:
    """Say how to measure the people in the other nation an index covers.

    It is said only when they are too many to point at anyone, and gives no
    count of them.
    """
    other = next(
        (index for nation, index in INDICES.items() if elsewhere[nation] >= threshold),
        None,
    )
    if other is None:
        return ""
    return (
        f" To measure the people placed in {other.name} against the "
        f"{other.adjective} index, set {said('catchment')} to '{other.name}'."
    )


def _note_in_index(
    counts: Counter[str],
    located: dict[str, int],
    privacy: LeftOut,
    trail: Trail,
    index: Index,
    threshold: int,
) -> None:
    """Write how many people were placed in a neighbourhood the index covers."""
    n_located = sum(located.values())
    total = sum(counts.values())
    outside = sentence_case(privacy.count(total - n_located))
    detail = (
        f"{outside} people live outside {index.name} or have a code the index "
        "does not list."
    )
    if privacy.total(n_located) is not None:
        detail = (
            f"{n_located} people live in a neighbourhood covered by the "
            f"{index.title}. {outside} live outside {index.name} or have a code "
            "the index does not list."
        )
    trail.working.append(
        Step(
            title="Joined neighbourhoods to the deprivation index",
            detail=detail,
            rows_in=privacy.total(total),
            rows_out=privacy.total(n_located),
        )
    )
    if total - n_located:
        trail.warnings.append(
            f"{outside} people were placed outside {index.name}, or in a "
            f"neighbourhood code the {YEAR} index does not list (for example a "
            f"2011 code). This result covers {index.name} only, so they are left "
            "out." + _run_again(_in_other_nations(counts, index), threshold)
        )


def _too_few_placed(outside: int, elsewhere: int, threshold: int, index: Index) -> str:
    """Say why too few people could be placed: few were given, or few fitted."""
    if outside < threshold:
        return (
            f"Fewer than {threshold} people could be placed in "
            f"{index.a_neighbourhood}, which is too few to give figures that do "
            "not point at individuals."
        )
    if elsewhere >= threshold:
        return (
            f"{elsewhere} people live in {index.others}. This result covers "
            f"{index.name} only, because each nation has its own index of "
            "deprivation, so too few are left to give figures."
        )
    return (
        f"{outside} people are outside {index.name}, or in a neighbourhood the "
        f"{YEAR} index does not list, so too few are left to give figures. Check "
        "the places in your data: a neighbourhood must be given by its 2021 "
        f"code, which starts with {index.nation}01."
    )


def _choose_catchment(
    located: dict[str, int],
    areas: dict[str, Area],
    wanted: Any,
    min_share: float,
    index: Index,
) -> Catchment:
    """Work out the area served, from the option or from where people live."""
    if wanted is not None:
        return _named_catchment(wanted, areas, index)
    return worked_out_catchment(located, areas, min_share, (index.nation,))


def _named_catchment(wanted: Any, areas: dict[str, Area], index: Index) -> Catchment:
    """Turn the catchment option into a set of local authorities."""
    entries = catchment_entries(wanted, "'England' or 'Wales'")
    covered = f"{YEAR} indices of deprivation"
    if whole_area(entries, tuple(INDICES), covered) == (index.nation,):
        return whole_nations(
            (index.nation,), f"You gave the whole of {index.name} as the area."
        )
    lad_names = {area.lad_code: area.lad_name for area in areas.values()}
    places = f"{index.adjective} local authorities in the {YEAR} index"
    chosen = matched_codes(entries, lad_names, tuple(INDICES), covered, places)
    return councils(chosen, areas, "You gave the area.")


# --- tables ----------------------------------------------------------------


def _decile_table(
    people: list[int],
    residents: list[float],
    hide: list[bool],
    trail: Trail,
    index: Index,
) -> Table:
    """People, residents and reach by deprivation decile, in the catchment."""
    total = sum(people)
    trail.hidden += sum(hide)
    trail.working.append(
        Step(
            title="Counted people and residents by deprivation decile",
            detail=(
                "Decile 1 is the most deprived tenth of neighbourhoods in "
                f"{index.name} and decile 10 the least. For each decile, the people "
                "you reached in the area you serve were set against everyone who "
                "lives in its neighbourhoods of that decile (mid-2022 "
                "population)."
            ),
            rows_in=total,
            rows_out=total,
        )
    )
    return band_table(
        "by_decile",
        "People and residents by deprivation decile, in the area you serve",
        "imd_decile",
        people,
        residents,
        hide,
    )


def _map_spec(threshold: int, index: Index) -> MapSpec:
    """Describe the map of the catchment."""
    return MapSpec(
        title="Deprivation and people reached, by neighbourhood",
        geography_type="LSOA",
        geography_year=2021,
        table="by_neighbourhood",
        code_column="geography_code",
        layers=(
            MapLayer(
                id="deprivation",
                label="Deprivation decile",
                value_column="imd_decile",
                kind="sequential",
                note=f"1 is the most deprived tenth of neighbourhoods in {index.name}.",
                categories=DECILES,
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
    index: Index,
) -> list[Figure]:
    """Build the headline figures."""
    threshold = privacy.threshold
    figures = [
        *people_figures(
            supplied,
            located,
            people,
            privacy,
            index.a_neighbourhood,
            "decile figures",
        ),
        share_figure(
            "share_most_deprived_10",
            "Share of your people in the area you serve who live in the 10% "
            f"most deprived neighbourhoods in {index.name}",
            people,
            hide,
            (0,),
            threshold,
        ),
        share_figure(
            "share_most_deprived_20",
            "Share of your people in the area you serve who live in the 20% "
            f"most deprived neighbourhoods in {index.name}",
            people,
            hide,
            MOST_DEPRIVED,
            threshold,
        ),
        Figure(
            "catchment_share_most_deprived_20",
            "Share of residents of the area you serve who live in the 20% "
            f"most deprived neighbourhoods in {index.name}",
            percent(sum(residents[:2]), sum(residents)),
            "percent",
            note="The comparison for the share of your people.",
            exact=before_rounding(sum(residents[:2]), sum(residents)),
        ),
    ]
    return figures + _reach_figures(people, hide, residents, threshold, index)


def _reach_figures(
    people: list[int],
    hide: list[bool],
    residents: list[float],
    threshold: int,
    index: Index,
) -> list[Figure]:
    """Reach per 1,000 in the most deprived fifth and in the rest."""
    groups = (
        (
            "reach_per_1000_most_deprived_20",
            "People reached per 1,000 residents in the neighbourhoods of the "
            f"area you serve that are among the 20% most deprived in {index.name}",
            MOST_DEPRIVED,
        ),
        (
            "reach_per_1000_elsewhere",
            "People reached per 1,000 residents in the rest of the area you serve",
            ELSEWHERE,
        ),
    )
    hidden = group_hidden(people, hide, MOST_DEPRIVED, threshold)
    return [
        reach_figure(figure_id, label, people, residents, positions, hidden)
        for figure_id, label, positions in groups
    ]


# --- what the person needs to know -----------------------------------------


def _answer(figures: list[Figure], whole_country: bool, index: Index) -> str:
    """Say whether the charity reaches the most deprived neighbourhoods."""
    shown = values(figures)
    ours = shown["share_most_deprived_20"]
    theirs = shown["catchment_share_most_deprived_20"]
    area = index.name if whole_country else AREA
    if theirs is None:
        return (
            f"The residents of {area} are not known, so your reach cannot be "
            "set against them."
        )
    if theirs == 0:
        return (
            f"No neighbourhood in {area} is among the 20% most deprived in "
            f"{index.name}, so none of your people there live in one."
        )
    if ours is None:
        return (
            f"Of everyone who lives in {area}, {number(theirs)}% live in the 20% "
            f"most deprived neighbourhoods in {index.name}. The share of your people "
            f"who do is {HIDDEN}."
        ) + left_out(shown)
    verdict = "in line with"
    if ours != theirs:
        verdict = "more than" if ours > theirs else "less than"
    again = index.name if whole_country else "that area"
    return (
        f"Of your people in {area}, {number(ours)}% live in the 20% most "
        f"deprived neighbourhoods in {index.name}. Of everyone who lives in {again}, "
        f"{number(theirs)}% do, so you reach those neighbourhoods {verdict} "
        "their share."
    ) + left_out(shown)


def _choices(catchment: Catchment, threshold: int, index: Index) -> tuple[Choice, ...]:
    """List the choices the analysis made."""
    return (
        Choice(
            id="deprivation_measure",
            label="Measure of deprivation",
            value=f"{index.title}, overall index",
            reason=f"It is the current official measure for {index.name}.",
        ),
        Choice(
            id="most_deprived",
            label="What counts as most deprived",
            value="Deciles 1 and 2: the 20% most deprived neighbourhoods",
            reason="This is the cut most funders use.",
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


ANALYSIS = Analysis(info=INFO, run=run)
