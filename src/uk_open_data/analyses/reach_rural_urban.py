"""Reach against rural and urban neighbourhoods: are we reaching rural areas?

Takes the postcodes of the people a charity helped (or counts already totalled
by neighbourhood), places each in a 2021 Lower layer Super Output Area, and sets
the result against the ONS Rural Urban Classification (2021): whether each
neighbourhood is urban, larger rural or smaller rural, and nearer to or further
from a major town or city. ONS classes every neighbourhood of England and Wales
on one scheme, so a result can cover both nations.
"""

from __future__ import annotations

from datetime import date

import narwhals as nw

import uk_open_data
from uk_open_data.analyses._answers import number, sentence_case, shown_first
from uk_open_data.analyses._deprivation import Area
from uk_open_data.analyses._labels import LABELS
from uk_open_data.analyses._model import (
    Analysis,
    AnalysisInfo,
    AnalysisInput,
    AnalysisInputError,
    AnalysisResult,
    Chart,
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
    area_choices,
    areas_in,
    authority_table,
    band_chart,
    band_figures,
    band_map,
    band_table,
    catchment_in_england_and_wales,
    checks,
    hide_people_totals,
    keep_catchment,
    named_area,
    nations_to_read,
    neighbourhood_table,
    note_catchment,
    note_hidden,
    note_kept_copy,
    note_kept_index,
    note_no_map,
    note_people,
    people_by_band,
    people_figures,
    reach_answer,
    reach_privacy,
    read_people,
    residents_by_band,
)
from uk_open_data.analyses._privacy import LeftOut, cells_to_hide
from uk_open_data.analyses._steps import (
    EVERYWHERE,
    POSTCODE_LOOKUP,
    SUPPRESS_BELOW,
    Trail,
    read_min_share,
    read_threshold,
)
from uk_open_data.analyses.sources import ONS_RURAL_URBAN_2021, kept_copy
from uk_open_data.rural_urban import (
    kept_rural_urban_note,
    load_rural_urban,
    rural_urban_path,
)
from uk_open_data.rural_urban.api import CLASSES

ANALYSIS_ID = "reach-rural-urban"
ANALYSIS_VERSION = "0.1"
KEY_FIGURES = (
    "share_rural",
    "catchment_share_rural",
    "reach_per_1000_rural",
    # These two stand in when a figure above is hidden.
    "people_in_catchment",
    "people_located",
)
# The six classes, in ONS's order: each class's band
# is its place in this order, from 1.
BANDS = {code: band for band, code in enumerate(CLASSES, start=1)}
NAMES = tuple(name for name, _ in CLASSES.values())
URBAN = tuple(i for i, (_, flag) in enumerate(CLASSES.values()) if flag == "Urban")
RURAL = tuple(i for i, (_, flag) in enumerate(CLASSES.values()) if flag == "Rural")
# The words for a class, and for the figures by class, and its column.
ONE = "a rural-urban class"
ABOUT = "figures by class"
COLUMN = "rural_urban_class"
# The rural neighbourhoods, as a person lives in them and as a place is among
# them.
LIVE_IN = "rural neighbourhoods"
AMONG = "those ONS classes as rural"
# The order the classes are shown in. It is ONS's order, not a scale: a larger
# rural place further from a city is not less rural than a smaller one nearer.
IN_ONS_ORDER = (
    "The classes are in ONS's order: urban, larger rural, then smaller rural, "
    "each nearer to a major town or city before further from one."
)
# What the classification is, as an area outside it is told.
COVERED = "rural-urban classes"

INFO = AnalysisInfo(
    id=ANALYSIS_ID,
    title="Reach against rural and urban neighbourhoods",
    question="Are we reaching people in rural areas as well as in towns and cities?",
    summary=(
        "Places the people you helped in their neighbourhoods and shows how "
        "many live in rural neighbourhoods of England and Wales, and in each "
        "of ONS's six rural and urban classes. It also compares your reach in "
        "the rural neighbourhoods of your area with your reach in the rest of "
        "it."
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
                "The area you serve: a list of local authority names or codes in "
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
    trail = Trail()
    given = read_people(analysis_input, trail)
    entries, whole = named_area(analysis_input.options.get("catchment"), COVERED)
    bands, kept_classes = _load_classes(trail)
    nations = nations_to_read(given.counts, entries)
    areas, kept = areas_in(nations, bands, trail)
    located = _keep_classed(given.counts, areas, threshold, analysis_input.mode.name)
    catchment = catchment_in_england_and_wales(
        located, areas, entries, whole, min_share, COVERED
    )
    in_catchment = keep_catchment(located, areas, catchment, threshold)
    # Nothing that counts people is written until the totals that would give
    # away a few people left out are known.
    privacy = hide_people_totals(given, located, in_catchment, threshold)
    note_people(given, trail, privacy)
    note_kept_copy(kept_classes, trail, COVERED)
    for index, note in kept:
        note_kept_index(note, trail, index)
    _note_classed(given.counts, located, privacy, trail, bands)
    note_catchment(located, in_catchment, catchment, privacy, trail, ABOUT)

    people = people_by_band(in_catchment, bands, len(BANDS))
    residents = residents_by_band(areas, bands, catchment, len(BANDS))
    hide = cells_to_hide(people, threshold, groups=(RURAL, URBAN))
    tables = [
        _class_table(people, residents, hide, trail),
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
                bands,
                COLUMN,
                "Neighbourhoods in the area you serve: rural-urban class and "
                "people reached",
                names=NAMES,
            )
        )
        map_spec = _map_spec(threshold)
    figures = _figures(
        given.supplied, sum(located.values()), people, residents, hide, privacy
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
        choices=(*trail.choices, *CHOICES, *area_choices(catchment, threshold)),
        checks=checks(analysis_input.mode.name, catchment),
        caveats=CAVEATS,
        warnings=tuple(trail.warnings),
        sources=tuple(trail.sources),
        privacy=reach_privacy(threshold, trail, ONE),
        charts=(_class_chart(),),
        answer=reach_answer(
            figures,
            catchment.label if catchment.whole_country else None,
            "rural",
            LIVE_IN,
            AMONG,
        ),
        key_figures=shown_first(figures, KEY_FIGURES),
    )


# --- the classification ---------------------------------------------------


def _load_classes(trail: Trail) -> tuple[dict[str, int], str | None]:
    """Load the class of every neighbourhood ONS classes, as its band.

    The classes are read from a copy kept on this machine when there is one
    (see :func:`uk_open_data.rural_urban.download_rural_urban`).

    Returns:
        Each neighbourhood's band, by its code, and the note of the copy kept on
        this machine, or None when the classes were downloaded.
    """
    kept = rural_urban_path() is not None
    try:
        classes = nw.from_native(load_rural_urban(), eager_only=True)
        note = kept_rural_urban_note()
    except ValueError as error:
        if not kept:
            raise
        msg = (
            "The rural-urban classes kept on this machine could not be read. "
            "Fetch them again with "
            "uk_open_data.rural_urban.download_rural_urban()."
        )
        raise AnalysisInputError(msg) from error
    source = ONS_RURAL_URBAN_2021
    trail.sources.append(source if note is None else kept_copy(source, note))
    return {
        str(code): BANDS[ruc]
        for code, ruc in zip(
            classes["geography_code"].to_list(),
            classes["ruc_code"].to_list(),
            strict=True,
        )
    }, note


def _keep_classed(
    counts: dict[str, int], areas: dict[str, Area], threshold: int, input_mode: str
) -> dict[str, int]:
    """Keep the people placed in a classed neighbourhood of England or Wales.

    Nothing is written yet: see :func:`_note_classed`.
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
            "in England or Wales, which is too few to give figures that do not "
            "point at individuals. The rural-urban classes do not cover Scotland "
            f"or Northern Ireland.{codes}"
        )
    return located


def _note_classed(
    counts: dict[str, int],
    located: dict[str, int],
    privacy: LeftOut,
    trail: Trail,
    bands: dict[str, int],
) -> None:
    """Write how many people were placed in a classed neighbourhood."""
    n_located = sum(located.values())
    total = sum(counts.values())
    outside = sentence_case(privacy.count(total - n_located))
    detail = (
        f"{outside} people live outside England and Wales or have a code the "
        "classification does not list."
    )
    if privacy.total(n_located) is not None:
        detail = (
            f"{n_located} people live in a neighbourhood ONS classes. {outside} "
            "live outside England and Wales or have a code the classification "
            "does not list."
        )
    rural = sum(1 for band in bands.values() if band - 1 in RURAL)
    trail.working.append(
        Step(
            title="Joined neighbourhoods to their rural-urban class",
            detail=(
                f"{detail} ONS classes {number(len(bands))} neighbourhoods, "
                f"{number(rural)} of them as rural."
            ),
            rows_in=privacy.total(total),
            rows_out=privacy.total(n_located),
        )
    )
    if total - n_located:
        trail.warnings.append(
            f"{outside} people were placed outside England and Wales, or in a "
            "neighbourhood code the classification does not list (for example "
            "a 2011 code). They are left out."
        )


# --- tables, chart and map -------------------------------------------------


def _class_table(
    people: list[int], residents: list[float], hide: list[bool], trail: Trail
) -> Table:
    """People, residents and reach by rural-urban class, in the catchment."""
    total = sum(people)
    trail.hidden += sum(hide)
    trail.working.append(
        Step(
            title="Counted people and residents by rural-urban class",
            detail=(
                f"{IN_ONS_ORDER} For each class, the people you reached in "
                "the area you serve were set against everyone who lives in its "
                "neighbourhoods of that class (mid-2022 population)."
            ),
            rows_in=total,
            rows_out=total,
        )
    )
    return band_table(
        "by_class",
        "People and residents by rural-urban class, in the area you serve",
        COLUMN,
        people,
        residents,
        hide,
        names=NAMES,
    )


def _class_chart() -> Chart:
    """The chart of people and residents by class."""
    return band_chart(
        "people_by_class",
        "Your people and residents of the area, by rural-urban class",
        "by_class",
        COLUMN,
        IN_ONS_ORDER,
    )


def _map_spec(threshold: int) -> MapSpec:
    """Describe the map of the catchment."""
    return band_map(
        "Rural and urban neighbourhoods and people reached",
        MapLayer(
            id="rural_urban",
            label="Rural-urban class",
            value_column=COLUMN,
            kind="ordinal",
            note=IN_ONS_ORDER,
            categories=NAMES,
            emphasis="high",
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
) -> list[Figure]:
    """Build the headline figures: rural and urban first."""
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
            "rural",
            LIVE_IN,
            AMONG,
            people,
            residents,
            hide,
            RURAL,
            URBAN,
            privacy.threshold,
        ),
    ]


# --- what the person needs to know -----------------------------------------


CAVEATS = (
    "The class describes neighbourhoods, not people. Rural neighbourhoods are "
    "large, and the people in one live in different ways.",
    '"Further from a major town or city" is about the size of places and the '
    "distance between them. It says nothing about buses or services: pair this "
    "result with reach against connectivity for that.",
    "The classes follow the 2021 Census. The residents are mid-2022 estimates.",
    "Reach per 1,000 uses all residents of all ages (mid-2022). If you serve "
    "one group, such as older people, the true reach among that group is "
    "higher.",
)

CHOICES = (
    Choice(
        id="rural_urban_measure",
        label="Measure of rural and urban",
        value="ONS Rural Urban Classification (2021) of neighbourhoods",
        reason=(
            "It is the official classification of neighbourhoods in England and Wales."
        ),
    ),
    Choice(
        id="rural",
        label="What counts as rural",
        value=(
            "The four rural classes: larger rural and smaller rural, nearer to "
            "and further from a major town or city"
        ),
        reason="ONS flags these four classes as rural.",
    ),
)


ANALYSIS = Analysis(info=INFO, run=run)
