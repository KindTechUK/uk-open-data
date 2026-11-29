"""Reach against deprivation: are we reaching the most deprived neighbourhoods?

Takes the postcodes of the people a charity helped (or counts already totalled
by neighbourhood), places each in a 2021 Lower layer Super Output Area, and sets
the result against the nation's own index of deprivation: the English
Indices of Deprivation 2025, or the Welsh Index of Multiple Deprivation 2025.
Each nation ranks only its own neighbourhoods, so a result covers one nation.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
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
    INDICES,
    WALES,
    YEAR,
    Area,
    Index,
    areas_from,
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
    Check,
    Choice,
    Figure,
    InputMode,
    MapLayer,
    MapSpec,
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
    HOW_TO_NAME_A_PLACE,
    NATIONS,
    POSTCODE_LOOKUP,
    SUPPRESS_BELOW,
    Counted,
    Placed,
    Trail,
    before_rounding,
    find_postcodes,
    nations_label,
    note_neighbourhood_counts,
    note_placed,
    percent,
    read_min_share,
    read_neighbourhood_counts,
    read_threshold,
    use_postcode_table,
    which_entries,
)
from uk_open_data.imd import imd_path, kept_imd_note, load_imd

ANALYSIS_ID = "reach-deprivation"
ANALYSIS_VERSION = "0.1"
KEY_FIGURES = (
    "share_most_deprived_20",
    "catchment_share_most_deprived_20",
    "reach_per_1000_most_deprived_20",
    # These two stand in when a figure above is hidden.
    "people_in_catchment",
    "people_located",
)
# When this share of the people located live outside the area, the answer says so.
LARGE_SHARE_OUTSIDE = 0.2
DECILES = tuple(range(1, 11))
MOST_DEPRIVED = (0, 1)  # positions of deciles 1 and 2
ELSEWHERE = tuple(range(2, 10))  # positions of deciles 3 to 10
# The nation of a neighbourhood code, by its first character: E01, W01, S01,
# and 95 or N for Northern Ireland.
NATION_OF_CODE = {"E": "E", "W": "W", "S": "S", "N": "N", "9": "N"}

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
    roles=(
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
    ),
    input_modes=(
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
    ),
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
        Option(
            name="catchment_min_share",
            label=LABELS["catchment_min_share"],
            description=(
                "When the area you serve is not given, a local authority "
                "joins it if it holds at least this share of the people "
                "located."
            ),
            default=0.05,
        ),
    ),
    coverage="England and Wales",
)


def _caveats(index: Index) -> tuple[str, ...]:
    """What the figures cannot say, for the nation the result covers."""
    others = nations_label((n for n in NATIONS if n != index.nation), "or")
    return (
        "Deprivation is measured for neighbourhoods, not people. Someone who "
        "lives in a deprived neighbourhood is not necessarily deprived, and the "
        "reverse.",
        f"Deciles rank neighbourhoods within {index.name} only. They cannot be "
        f"compared with the indices for {others}.",
        "Reach per 1,000 uses all residents of all ages. If you serve one "
        "group, such as older people, the true reach among that group is higher.",
    )


DECILE_CHART = Chart(
    id="people_by_decile",
    title="Your people and residents of the area, by deprivation decile",
    table="by_decile",
    category_column="imd_decile",
    series=(
        ChartSeries("share_of_people", "Your people", "percent"),
        ChartSeries("share_of_residents", "Residents of the area", "percent"),
    ),
    note="Decile 1 is the most deprived tenth of neighbourhoods in the nation.",
)


@dataclass(frozen=True)
class _Catchment:
    """The area the charity serves, as a set of local authorities."""

    lad_codes: frozenset[str]
    names: tuple[str, ...]
    reason: str
    country: str
    whole_country: bool = False

    @property
    def label(self) -> str:
        """The catchment in words."""
        return self.country if self.whole_country else ", ".join(self.names)


def run(analysis_input: AnalysisInput) -> AnalysisResult:
    """Run the analysis. Use :func:`uk_open_data.analyses.run_analysis` to call it."""
    threshold = read_threshold(analysis_input.options)
    min_share = read_min_share(analysis_input.options)
    trail = Trail()
    given: Placed | Counted
    if analysis_input.mode.name == "postcodes":
        given = find_postcodes(
            analysis_input.values["postcode"],
            use_postcode_table(analysis_input.options),
            trail,
        )
    else:
        given = read_neighbourhood_counts(
            analysis_input.values["lsoa_code"], analysis_input.values["count"]
        )
    wanted = analysis_input.options.get("catchment")
    index = _choose_index(wanted, given.counts)
    areas, kept_note = _load_areas(index, trail)
    located = _keep_in_index(given.counts, areas, threshold, index)
    catchment = _choose_catchment(located, areas, wanted, min_share, index)
    in_catchment = _keep_catchment(located, areas, catchment, threshold)
    # Nothing that counts people is written until the totals that would give
    # away a few people left out are known.
    n_located = sum(located.values())
    privacy = hide_totals(
        sum(in_catchment.values()),
        (
            (n_located - sum(in_catchment.values()),),
            (sum(given.counts.values()) - n_located,),
            *given.left_out,
        ),
        threshold,
    )
    if isinstance(given, Placed):
        note_placed(given, trail, privacy)
    else:
        note_neighbourhood_counts(given, trail, privacy)
    _note_kept_index(kept_note, trail)
    _note_in_index(given.counts, located, privacy, trail, index, threshold)
    _note_catchment(located, in_catchment, catchment, privacy, trail)

    people = _by_decile(in_catchment, areas)
    residents = _residents_by_decile(areas, catchment)
    hide = cells_to_hide(people, threshold, groups=(MOST_DEPRIVED, ELSEWHERE))
    tables = [
        _decile_table(people, residents, hide, trail, index),
        _authority_table(located, areas, catchment, privacy, trail),
    ]
    map_spec = None
    if catchment.whole_country:
        trail.warnings.append(
            "No map was made because the area you serve is the whole of "
            f"{index.name}. Name local authorities in {said('catchment')} to get "
            "one."
        )
    else:
        tables.append(_neighbourhood_table(in_catchment, areas, catchment, threshold))
        map_spec = _map_spec(threshold, index)
    figures = _figures(
        given.supplied, n_located, people, residents, hide, privacy, index
    )
    trail.hidden += sum(figure.suppressed for figure in figures)
    trail.working.append(
        Step(
            title="Hid small counts",
            detail=(
                f"Counts from 1 to {threshold - 1} for a named place or a "
                "deprivation decile, or of people left out, were hidden, along "
                "with anything that would let them be worked out. "
                f"{trail.hidden} cells or figures were hidden."
            ),
        )
    )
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
        checks=_checks(analysis_input.mode.name, catchment),
        caveats=_caveats(index),
        warnings=tuple(trail.warnings),
        sources=tuple(trail.sources),
        privacy=_privacy(threshold, trail),
        charts=(
            replace(
                DECILE_CHART,
                note="Decile 1 is the most deprived tenth of neighbourhoods in "
                f"{index.name}.",
            ),
        ),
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
        named = nations_named(item for item in items if isinstance(item, str))
    if len(named) > 1:
        msg = (
            f"{said('catchment')} names places in England and in Wales. Each "
            "nation has its own index of deprivation, so name places in one "
            "nation and run the analysis again for the other."
        )
        raise AnalysisInputError(msg, option="catchment")
    if named:
        return INDICES[named.pop()]
    placed: Counter[str] = Counter()
    for code, n in counts.items():
        placed[NATION_OF_CODE.get(code[:1].upper(), "")] += n
    return WALES if placed["W"] > placed["E"] else INDICES["E"]


def _load_areas(index: Index, trail: Trail) -> tuple[dict[str, Area], str | None]:
    """Load a nation's index as one record per neighbourhood.

    The index is read from a copy kept on this machine when there is one (see
    :func:`uk_open_data.imd.keep_imd`), and the result then says so.

    Returns:
        One record per neighbourhood, and the note of the copy kept on this
        machine, or None when the index was downloaded. The working says so
        later, with :func:`_note_kept_index`, after the rows that were read.
    """
    kept = imd_path(YEAR, index.name) is not None
    try:
        loaded = load_imd(nation=index.name, year=YEAR)
        note = kept_imd_note(YEAR, index.name)
    except ValueError as error:
        if not kept:
            raise
        how = "()" if index.nation == "E" else f"({YEAR}, {index.name!r})"
        msg = (
            "The deprivation index kept on this machine could not be read. "
            f"Fetch it again with uk_open_data.imd.download_imd{how}."
        )
        raise AnalysisInputError(msg) from error
    trail.sources.extend(index.cite(note))
    return areas_from(loaded), note


def _note_kept_index(note: str | None, trail: Trail) -> None:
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
    elsewhere: Counter[str] = Counter()
    for code, n in counts.items():
        nation = NATION_OF_CODE.get(code[:1].upper())
        if nation is not None and nation != index.nation:
            elsewhere[nation] += n
    return elsewhere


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
        others = nations_label((n for n in NATIONS if n != index.nation), "or")
        return (
            f"{elsewhere} people live in {others}. This result covers "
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
) -> _Catchment:
    """Work out the area served, from the option or from where people live."""
    if wanted is not None:
        return _named_catchment(wanted, areas, index)
    per_authority: Counter[str] = Counter()
    for code, n in located.items():
        per_authority[areas[code].lad_code] += n
    total = sum(per_authority.values())
    chosen = [lad for lad, n in per_authority.most_common() if n / total >= min_share]
    if not chosen:
        return _Catchment(
            lad_codes=frozenset(),
            names=(index.name,),
            reason=(
                "No local authority holds as much as "
                f"{min_share:.0%} of the people located, so the whole of "
                f"{index.name} is used."
            ),
            country=index.name,
            whole_country=True,
        )
    lad_names = _authority_names(areas)
    return _Catchment(
        lad_codes=frozenset(chosen),
        names=tuple(lad_names[lad] for lad in chosen),
        reason=(
            f"Each of these local authorities holds at least {min_share:.0%} "
            "of the people located."
        ),
        country=index.name,
    )


def _named_catchment(wanted: Any, areas: dict[str, Area], index: Index) -> _Catchment:
    """Turn the catchment option into a set of local authorities."""
    items = [wanted] if isinstance(wanted, str) else wanted
    if (
        not isinstance(items, list | tuple)
        or not items
        or not all(isinstance(item, str) and item.strip() for item in items)
    ):
        msg = (
            f"{said('catchment')} must be a local authority name or code, a "
            "list of them, or 'England' or 'Wales'."
        )
        raise AnalysisInputError(msg, option="catchment")
    cleaned = [item.strip() for item in items]
    if [item.lower() for item in cleaned] == [index.name.lower()]:
        return _Catchment(
            lad_codes=frozenset(),
            names=(index.name,),
            reason=f"You gave the whole of {index.name} as the area.",
            country=index.name,
            whole_country=True,
        )
    lad_names = _authority_names(areas)
    by_key = {code.lower(): code for code in lad_names}
    by_key.update({name.lower(): code for code, name in lad_names.items()})
    unknown = [
        position
        for position, item in enumerate(cleaned, start=1)
        if item.lower() not in by_key
    ]
    if unknown:
        msg = (
            f"These entries in {said('catchment')} are not {index.adjective} "
            f"local authorities in the {YEAR} index: "
            f"{which_entries(unknown, len(cleaned))}. "
            f"{HOW_TO_NAME_A_PLACE}"
        )
        raise AnalysisInputError(msg, option="catchment")
    chosen = list(dict.fromkeys(by_key[item.lower()] for item in cleaned))
    return _Catchment(
        lad_codes=frozenset(chosen),
        names=tuple(lad_names[lad] for lad in chosen),
        reason="You gave the area.",
        country=index.name,
    )


def _authority_names(areas: dict[str, Area]) -> dict[str, str]:
    """Return local authority code to name for every authority in the index."""
    return {area.lad_code: area.lad_name for area in areas.values()}


def _inside(area: Area, catchment: _Catchment) -> bool:
    """Return True when a neighbourhood is in the catchment."""
    return catchment.whole_country or area.lad_code in catchment.lad_codes


def _keep_catchment(
    located: dict[str, int],
    areas: dict[str, Area],
    catchment: _Catchment,
    threshold: int,
) -> dict[str, int]:
    """Keep the people who live in the catchment.

    Nothing is written yet: see :func:`_note_catchment`.
    """
    inside = {code: n for code, n in located.items() if _inside(areas[code], catchment)}
    if sum(inside.values()) < threshold:
        msg = (
            f"Fewer than {threshold} of the people located live in the area "
            f"you serve ({catchment.label}), which is too few to give figures "
            f"that do not point at individuals. Check {said('catchment')}."
        )
        raise AnalysisInputError(msg, option="catchment")
    return inside


def _note_catchment(
    located: dict[str, int],
    inside: dict[str, int],
    catchment: _Catchment,
    privacy: LeftOut,
    trail: Trail,
) -> None:
    """Write how many of the people located live in the catchment."""
    n_located = sum(located.values())
    n_inside = sum(inside.values())
    shown = privacy.total(n_located)
    of_the = "of the" if shown is None else f"of the {shown}"
    trail.working.append(
        Step(
            title="Set the area you serve",
            detail=(
                f"Area: {catchment.label}. {catchment.reason} "
                f"{n_inside} {of_the} people located live in it. "
                "The decile figures and the map cover these people."
            ),
            rows_in=shown,
            rows_out=n_inside,
        )
    )
    if n_inside < n_located:
        trail.warnings.append(
            f"{sentence_case(privacy.count(n_located - n_inside))} people live "
            "outside the area you serve. They are counted in the local "
            "authority table but not in the decile figures. Change "
            f"{said('catchment')} to include them."
        )


def _by_decile(counts: dict[str, int], areas: dict[str, Area]) -> list[int]:
    """Total people by deprivation decile, most deprived first."""
    totals = [0] * len(DECILES)
    for code, n in counts.items():
        totals[areas[code].decile - 1] += n
    return totals


def _residents_by_decile(areas: dict[str, Area], catchment: _Catchment) -> list[float]:
    """Total catchment residents by deprivation decile, most deprived first."""
    totals = [0.0] * len(DECILES)
    for area in areas.values():
        if _inside(area, catchment):
            totals[area.decile - 1] += area.residents
    return totals


# --- tables ----------------------------------------------------------------


def _per_1000(people: int, residents: float) -> float | None:
    """Return people per 1,000 residents, or None when nobody lives there."""
    return round(1000 * people / residents, 2) if residents else None


def _decile_table(
    people: list[int],
    residents: list[float],
    hide: list[bool],
    trail: Trail,
    index: Index,
) -> Table:
    """People, residents and reach by deprivation decile, in the catchment."""
    total = sum(people)
    all_residents = sum(residents)
    rows = [
        {
            "imd_decile": decile,
            "people": None if hidden else n,
            "share_of_people": None if hidden else percent(n, total),
            "residents": round(lived),
            "share_of_residents": percent(lived, all_residents),
            "people_per_1000": None if hidden else _per_1000(n, lived),
            "suppressed": hidden,
        }
        for decile, n, lived, hidden in zip(
            DECILES, people, residents, hide, strict=True
        )
    ]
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
    return Table(
        id="by_decile",
        title="People and residents by deprivation decile, in the area you serve",
        columns=(
            "imd_decile",
            "people",
            "share_of_people",
            "residents",
            "share_of_residents",
            "people_per_1000",
            "suppressed",
        ),
        rows=rows,
    )


def _authority_table(
    located: dict[str, int],
    areas: dict[str, Area],
    catchment: _Catchment,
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
    lad_names = _authority_names(areas)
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
    unnamed = [n for n, _ in rest if n < threshold]

    def share(n: int, hidden: bool) -> float | None:
        return None if hidden or hide_rest else percent(n, total)

    def row(n: int, lad: str, hidden: bool, inside: bool) -> dict[str, Any]:
        return {
            "lad_code": lad,
            "lad_name": lad_names[lad],
            "local_authorities": 1,
            "people": None if hidden else n,
            "share_of_people": share(n, hidden),
            "in_catchment": inside,
            "suppressed": hidden,
        }

    rows = [
        row(n, lad, hidden, True)
        for (n, lad), hidden in zip(core, hide_core, strict=True)
    ]
    rows += [row(n, lad, False, catchment.whole_country) for n, lad in named]
    if unnamed:
        trail.hidden += hide_rest
        rows.append(
            {
                "lad_code": None,
                "lad_name": "Other local authorities",
                # Each holds someone, so how many there are could give the
                # number of a few people away.
                "local_authorities": None if hide_rest else len(unnamed),
                "people": None if hide_rest else sum(unnamed),
                "share_of_people": share(sum(unnamed), hide_rest),
                "in_catchment": catchment.whole_country,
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


def _neighbourhood_table(
    in_catchment: dict[str, int],
    areas: dict[str, Area],
    catchment: _Catchment,
    threshold: int,
) -> Table:
    """One row per catchment neighbourhood, with people in bands, for the map."""
    # Only the catchment is sorted, not all 33,000 neighbourhoods of England.
    inside = [area for area in areas.values() if _inside(area, catchment)]
    rows = [
        {
            "geography_code": area.code,
            "geography_name": area.name,
            "lad_name": area.lad_name,
            "imd_decile": area.decile,
            "residents": round(area.residents),
            "people_band": count_band(in_catchment.get(area.code, 0), threshold),
        }
        for area in sorted(inside, key=lambda item: item.code)
    ]
    return Table(
        id="by_neighbourhood",
        title=(
            "Neighbourhoods in the area you serve: deprivation decile and "
            "people reached"
        ),
        headings={"geography_name": "Neighbourhood"},
        columns=(
            "geography_code",
            "geography_name",
            "lad_name",
            "imd_decile",
            "residents",
            "people_band",
        ),
        rows=rows,
        detail=True,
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
            MapLayer(
                id="people",
                label="People reached",
                value_column="people_band",
                kind="ordinal",
                note=(
                    "The lowest band includes zero, so a neighbourhood with a "
                    "few people looks the same as one with none."
                ),
                categories=tuple(band_labels(threshold)),
            ),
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
        privacy.figure("people_supplied", "People in the data you gave", supplied),
        privacy.figure(
            "people_located", f"People placed in {index.a_neighbourhood}", located
        ),
        Figure(
            "people_in_catchment",
            "People who live in the area you serve",
            sum(people),
            "people",
            note="The decile figures below are about these people.",
        ),
        _share_figure(
            "share_most_deprived_10",
            "Share of your people in the area you serve who live in the 10% "
            f"most deprived neighbourhoods in {index.name}",
            people,
            hide,
            (0,),
            threshold,
        ),
        _share_figure(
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


def _share_figure(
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
        _reach_figure(figure_id, label, people, residents, positions, hidden)
        for figure_id, label, positions in groups
    ]


def _reach_figure(
    figure_id: str,
    label: str,
    people: list[int],
    residents: list[float],
    positions: tuple[int, ...],
    hidden: bool,
) -> Figure:
    """One reach figure for a group of deciles."""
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
        _per_1000(reached, lived),
        "per_1000",
        exact=before_rounding(reached, lived, 1000),
    )


# --- what the person needs to know -----------------------------------------


def _answer(figures: list[Figure], whole_country: bool, index: Index) -> str:
    """Say whether the charity reaches the most deprived neighbourhoods."""
    shown = values(figures)
    ours = shown["share_most_deprived_20"]
    theirs = shown["catchment_share_most_deprived_20"]
    area = index.name if whole_country else AREA
    if not theirs:
        return (
            f"No neighbourhood in {area} is among the 20% most deprived in "
            f"{index.name}, so none of your people there live in one."
        )
    if ours is None:
        return (
            f"Of everyone who lives in {area}, {number(theirs)}% live in the 20% "
            f"most deprived neighbourhoods in {index.name}. The share of your people "
            f"who do is {HIDDEN}."
        ) + _left_out(shown)
    verdict = "in line with"
    if ours != theirs:
        verdict = "more than" if ours > theirs else "less than"
    again = index.name if whole_country else "that area"
    return (
        f"Of your people in {area}, {number(ours)}% live in the 20% most "
        f"deprived neighbourhoods in {index.name}. Of everyone who lives in {again}, "
        f"{number(theirs)}% do, so you reach those neighbourhoods {verdict} "
        "their share."
    ) + _left_out(shown)


def _left_out(shown: dict[str, Any]) -> str:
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


def _choices(catchment: _Catchment, threshold: int, index: Index) -> tuple[Choice, ...]:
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


def _checks(mode: str, catchment: _Catchment) -> tuple[Check, ...]:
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


def _privacy(threshold: int, trail: Trail) -> Privacy:
    """Summarise how the result protects people."""
    return Privacy(
        suppress_below=threshold,
        cells_suppressed=trail.hidden,
        row_level_output=False,
        sent_to_third_parties=tuple(trail.sent),
        notes=(
            "A count is hidden when it is small and is about a named place or "
            "a deprivation decile.",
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


ANALYSIS = Analysis(info=INFO, run=run)
