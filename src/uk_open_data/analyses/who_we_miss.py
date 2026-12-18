"""Who we are missing: who do we reach less than their share of the people here?

Takes the group each person a charity helped belongs to (ethnic group, sex,
disability or age), counts people by group, and sets their shares against the shares of
residents of the charity's area in the 2021 Census. It is the method of the
Sobus case study as a function.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from typing import Any

import narwhals as nw

import uk_open_data
from uk_open_data import _caches
from uk_open_data._kept import kept_file, read_kept, write_kept
from uk_open_data.analyses._answers import (
    AREA,
    names,
    number,
    sentence_case,
    shown_first,
)
from uk_open_data.analyses._inputs import is_blank, to_count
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
    Option,
    OptionChoice,
    Privacy,
    Role,
    Step,
    Table,
)
from uk_open_data.analyses._privacy import (
    LEFT_OUT_NOTE,
    SECOND_COUNT_NOTE,
    LeftOut,
    cells_to_hide,
    hide_totals,
    is_small,
)
from uk_open_data.analyses._steps import (
    COUNTRIES,
    EVERYWHERE,
    LOCAL_AUTHORITY,
    NOT_A_COUNT,
    POSTCODE_LOOKUP,
    SUPPRESS_BELOW,
    Placed,
    Trail,
    bad_counts,
    before_rounding,
    find_postcodes,
    named_areas,
    note_moved_codes,
    note_placed,
    note_wider_areas,
    percent,
    read_min_share,
    read_threshold,
    use_postcode_table,
)
from uk_open_data.analyses.sources import (
    CENSUS_AGE,
    CENSUS_DISABILITY,
    CENSUS_ETHNIC_GROUP,
    CENSUS_SEX,
    KEPT_COPY_USED,
    kept_copy,
    nomis_table,
)
from uk_open_data.areas import local_authorities, retired, todays_codes
from uk_open_data.ons import load_ons

ANALYSIS_ID = "who-we-miss"
ANALYSIS_VERSION = "0.2"
# People matched to no group are left out of every share, so they are shown
# beside the people who were matched.
KEY_FIGURES = (
    "groups_under_represented",
    "people_matched",
    "people_not_matched",
    # This stands in when the figure above is hidden.
    "residents",
)
RESIDENTS_FOLDER = "residents"
RESIDENTS_FILE_FORMAT = "kindtech-residents-1"
# Nomis code for a count of people, as opposed to a percentage.
COUNT_MEASURE = 20100
# Below this many people, a gap between shares can easily be chance.
FEW_PEOPLE = 100


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


# Words that mark a label as "not known", whatever else it says.
NOT_KNOWN = frozenset(
    {
        "unknown",
        "prefer",
        "refused",
        "declined",
        "withheld",
        "missing",
        "stated",
        "recorded",
    }
)
# More of them for disability only, as in "Disability not known" or "Unsure
# whether disabled", which would otherwise be read as Disabled.
DISABILITY_NOT_KNOWN = NOT_KNOWN | _words(
    "known know sure unsure disclose disclosed rather answer answered "
    "response applicable given provided asked information data"
)
# Words that say a person is disabled, in English and Welsh. "Limited" is the
# census's word, as in "Day-to-day activities limited a lot", and counts only
# as the census uses it (see _disability_wording). A label that names a condition
# without saying it disables, such as "Deaf" or "Mental health condition", is not
# matched: the census counts people whose condition does not limit them as not
# disabled, and the charity says where such a label belongs in `groups`.
DISABLED_WORDS = _words(
    "disabled disability disabilities limited impairment impairments impaired "
    "anabl anabledd anableddau"
)
# Words that turn a word for disability round, as in "Not disabled", "No
# disability", "I don't have a disability" or "Ddim yn anabl".
NEGATIONS = _words(
    "no non not without never don doesn isn aren wasn haven hasn didn dim ddim heb nid"
)
# The words that may stand between a negation and the word it turns round, as
# in "I do not consider myself to have a disability". Another word for
# disability may too, as in "I don't have a disability or impairment". Any other
# word between them, as in "Not registered disabled", leaves the label unclear.
BETWEEN = _words(
    "t a an any have has had got be been am is are to as consider considered "
    "myself themselves yourself longer or and yn n yw wyf"
)
# Phrases are found in a label's words joined by spaces, with a space at each
# end, so that they match whole words.
# The census's answer for a condition that does not limit day-to-day activities.
NOT_AT_ALL = " not at all "
# A label that ends in one of these says no, as in "Disability: No". One that
# names disability and ends in a Welsh no says no too, as in "Anabl: Nac oes",
# but a Welsh yes or no on its own is set in `groups`.
ENDS_NO = (" no ", " none ")
WELSH_NO = (" dim ", " nac oes ", " nac ydw ", " nac ydy ")
# A yes in English or Welsh, but not the "oes" of the Welsh no "nac oes".
SAYS_YES = re.compile(r"(?<! nac) (?:yes|oes|ydw|ydy) ")
# A whole label that says a person has no condition of any kind: the census's
# "No long term physical or mental health conditions", or "None of the above"
# on a form that lists conditions. "No mental health condition" rules out one
# kind only, and "No reply" says nothing about conditions.
NO_CONDITION = re.compile(
    r" (?:none of (?:the above|these)"
    r"|no (?:long ?(?:term|standing|lasting) )?(?:physical or mental )?"
    r"(?:health |medical )?(?:conditions?|illness(?:es)?)) "
)
# The census counts residents by single year of age, up to 100 and over.
OLDEST = 100
# Each kind of band a whole label can give, in English or Welsh, with "aged",
# "oed" or "years" around it or not, and the ages it gives from the numbers in
# it. Each is a pattern whose groups hold those numbers, written in the syntax
# Python and JavaScript share, and matched in full, ignoring case. A label with
# any other words is not a band, so it says nothing more about a person than
# the band does. A word that joins two parts has spaces round it, so "4a12" is
# no band.
_NUMBER = r"(\d{1,3})"
_OED = r"(?:[mb]lwydd\s*)?oed"
_YEARS = rf"(?:years?|yrs?|y[./]?o|{_OED}|mlynedd)"
# A number, with "years" after it or not.
_AGE = rf"{_NUMBER}(?:\s*{_YEARS})?"
# What joins an age to "over" or "under".
_AND = r"(?:\s*&\s*|\s+(?:and|or|a|neu)\s+)"
_BANDS: tuple[tuple[str, Callable[..., tuple[int, int]]], ...] = (
    # "18-24", "18 to 24", "Between 18 and 24", "18 i 24", "Rhwng 18 a 24".
    (
        rf"(?:(?:between|rhwng)\s*)?{_NUMBER}"
        rf"(?:\s*(?:[-\u2010\u2011\u2013\u2014\u2212&]|to)\s*|\s+(?:and|i|a)\s+)"
        rf"{_NUMBER}",
        lambda youngest, oldest: (youngest, oldest),
    ),
    # "65+", "65 years and over", "65 oed a throsodd", ">=65", and "Over 65"
    # and "Dros 65", as forms mean by "over 65".
    (
        rf"{_AGE}(?:\s*(?:\+|plus)"
        rf"|{_AND}(?:over|older|above|h[y\u0177]n|throsodd))"
        rf"|(?:over|>=|\u2265|dros)\s*{_NUMBER}s?",
        lambda age: (age, OLDEST),
    ),
    # ">64", strictly, as "<" is: 65 and over.
    (rf">\s*{_NUMBER}", lambda age: (age + 1, OLDEST)),
    # "Under 18", "Under-18s", "U18", "Below 18", "<18", "O dan 18" or
    # "Dan 18 oed": to 17. "Dan" alone is also a name, so it needs "oed".
    (
        rf"(?:under|below|less\s*than|<|u|o\s*dan)[\s-]*{_NUMBER}s?"
        rf"|dan\s*{_NUMBER}\s*{_OED}",
        lambda age: (0, age - 1),
    ),
    # "Up to 16", "<=16", "Hyd at 16", "16 and under", "16 or younger" or
    # "16 a iau": to 16.
    (
        rf"(?:up\s*to|<=|\u2264|hyd\s*at)\s*{_NUMBER}"
        rf"|{_AGE}{_AND}(?:under|younger|below|iau)",
        lambda age: (0, age),
    ),
)
# Spaces can be taken only one way, so a long run of them cannot make
# matching slow, even where they are not read as one first.
_BEFORE = r"\s*(?:(?:aged?|ages|oed)(?:\s*:)?\s*)?"
_AFTER = rf"(?:\s*{_YEARS}(?:[\s-]*olds?)?)?\.?\s*"
AGE_BAND = rf"{_BEFORE}(?:{'|'.join(pattern for pattern, _ in _BANDS)}){_AFTER}"
_BAND_READERS = tuple(
    (re.compile(rf"{_BEFORE}(?:{pattern}){_AFTER}", re.IGNORECASE), ages)
    for pattern, ages in _BANDS
)
# A person's exact age, such as "34", which a table with blanks holds as "34.0".
_EXACT_AGE = re.compile(rf"{_BEFORE}{_NUMBER}(?:\.0+)?{_AFTER}", re.IGNORECASE)
# A label that is a date, such as a spreadsheet makes of an age band: "05-Sep"
# or "Sep-05" from "5-9", or "2026-09-05 00:00:00" read from a workbook.
_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?"
    r"|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_DATE = re.compile(
    rf"\d{{1,2}}[-/ ]{_MONTH}(?:[-/ ]\d{{2,4}})?|{_MONTH}[-/ ]\d{{2,4}}"
    r"|\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}(?: \d{1,2}:\d{2}(?::\d{2})?)?"
)
# The bands an exact age goes in when none of the labels' bands holds it, cut
# to the ages those bands leave: the census's broad bands, with its youngest
# and its oldest joined.
BROAD_BANDS = ((0, 15), (16, 24), (25, 34), (35, 49), (50, 64), (65, 74), (75, OLDEST))


@dataclass(frozen=True)
class _Group:
    """One census group, and the words that mark it in a charity's own labels.

    The disability groups have no words: _match_disability reads their labels.
    """

    key: str
    census_prefix: str
    words: frozenset[str] = frozenset()


@dataclass(frozen=True)
class _Characteristic:
    """Something the census counts residents by."""

    id: str
    label: str
    dataset: str
    dimension: str
    groups: tuple[_Group, ...]
    caveat: str
    # What a person must confirm about this characteristic in particular.
    checks: tuple[Check, ...] = ()
    # The categories to fetch, in Nomis's own form, when not all of them.
    categories: str | None = None
    # The residents your people are set against, and what the result says of
    # them, when not every resident of the area is compared.
    residents: str = "residents"
    residents_label: str = "Residents of the area you serve in the 2021 Census"
    residents_caveat: str = (
        "Residents are everyone counted in the area on census day, 21 March "
        "2021, of every age. The make-up of some areas has changed since."
    )
    groups_reason: str = (
        "These are the groups the 2021 Census publishes for every local "
        "authority. Your labels were matched to them by their wording, unless "
        f"{said('groups')} set them."
    )

    @property
    def keys(self) -> tuple[str, ...]:
        """The group names, in census order."""
        return tuple(group.key for group in self.groups)


# Census 2021 table TS021 lists the five high-level groups in this order.
ETHNIC_GROUP = _Characteristic(
    id="ethnic_group",
    label="Ethnic group",
    dataset=CENSUS_ETHNIC_GROUP,
    dimension="c2021_eth_20",
    groups=(
        _Group("Asian", "Asian", _words("asian indian pakistani bangladeshi chinese")),
        _Group("Black", "Black", _words("black african caribbean")),
        _Group("Mixed", "Mixed", _words("mixed multiple dual")),
        _Group("White", "White", _words("white irish gypsy traveller roma")),
        _Group("Other", "Other ethnic group", _words("arab")),
    ),
    caveat=(
        "The five groups are broad. A group that looks well reached can hold "
        "smaller communities that are not."
    ),
)
SEX = _Characteristic(
    id="sex",
    label="Sex",
    dataset=CENSUS_SEX,
    dimension="c_sex",
    groups=(
        _Group("Female", "Female", _words("f female woman women girl girls")),
        _Group("Male", "Male", _words("m male man men boy boys")),
    ),
    caveat=(
        "The census recorded sex as female or male. People your data "
        "describes differently cannot be set against it and are left out."
    ),
)
# The census counts people as disabled under the Equality Act 2010 when a
# long-term condition limits their day-to-day activities a little or a lot.
# "Yes" is read as an answer to "Are you disabled?", and a check asks whether
# the charity's form asked that.
DISABILITY = _Characteristic(
    id="disability",
    label="Disability",
    dataset=CENSUS_DISABILITY,
    dimension="c2021_disability_5",
    groups=(
        _Group("Disabled", "Disabled under the Equality Act"),
        _Group("Not disabled", "Not disabled under the Equality Act"),
    ),
    # The caveat and the check avoid the labels charities' forms use, such as
    # "A little" or "Mental health condition": the connector withholds a
    # result that repeats one.
    caveat=(
        "The census counts people as disabled, as the Equality Act 2010 "
        "defines it, when a condition that lasts a year or more limits what "
        "they can do day to day. People with a condition that does not limit "
        "them are counted as not disabled."
    ),
    checks=(
        Check(
            id="disability_question",
            question="Did a yes on your form mean the person is disabled?",
            why=(
                "A yes is counted as disabled. The census counts people as "
                "disabled only when a condition limits what they can do day to "
                "day. If your form asked a wider question, about any condition "
                "people have, a yes takes in people the census counts as not "
                "disabled, and your people look more often disabled than "
                f"residents. Set where your answers belong in {said('groups')}."
            ),
        ),
    ),
)


def _census_age(age: int) -> str:
    """The name Census 2021 table TS007 gives a single year of age."""
    if age == 0:
        return "Aged under 1 year"
    if age == 1:
        return "Aged 1 year"
    if age == OLDEST:
        return f"Aged {OLDEST} years and over"
    return f"Aged {age} years"


# Census 2021 table TS007 counts residents by single year of age. Codes 1 to
# 101 are those years; the others are totals of bands, which are not fetched.
# A charity's own bands are compared, read from its labels: see _age_groups.
AGE = _Characteristic(
    id="age",
    label="Age",
    dataset=CENSUS_AGE,
    dimension="c2021_age_102",
    groups=tuple(
        _Group(str(age), _census_age(age), frozenset()) for age in range(OLDEST + 1)
    ),
    caveat="Your people's ages are as you recorded them.",
    categories="1...101",
    residents="residents of the ages compared",
    residents_label=(
        "Residents of the ages compared in the area you serve, in the 2021 Census"
    ),
    residents_caveat=(
        "Residents are those counted in the area on census day, 21 March 2021, "
        "of the ages your groups cover. They are older now, and the make-up of "
        "some areas has changed since."
    ),
    groups_reason=(
        "These are the age bands your labels give, and the census's broad bands "
        "for exact ages that none of your bands holds. The 2021 Census counts "
        "residents of every age in every local authority."
    ),
)
CHARACTERISTICS = {item.id: item for item in (ETHNIC_GROUP, SEX, DISABILITY, AGE)}

INFO = AnalysisInfo(
    id=ANALYSIS_ID,
    title="Who we are missing",
    question="Who do we reach less than their share of the people who live here?",
    summary=(
        "Counts the people you helped by ethnic group, sex, disability or age, "
        "and sets their shares against the shares of residents of your area in the "
        "2021 Census. It shows which groups you reach less than you would "
        "expect."
    ),
    version=ANALYSIS_VERSION,
    roles=(
        Role(
            name="group",
            description=(
                "The group each person belongs to, in your own words, such as "
                "their ethnic group."
            ),
            example="Black Caribbean",
            # A label can be the same as a census group name, the name of a
            # characteristic such as "Disability", or an age band such as
            # "18-24", and the result can name those. It repeats no other label.
            reported=True,
            reported_values=(
                *(
                    key
                    for item in CHARACTERISTICS.values()
                    if item is not AGE
                    for key in item.keys
                ),
                *(item.label for item in CHARACTERISTICS.values()),
            ),
            reported_pattern=AGE_BAND,
        ),
        Role(
            name="postcode",
            description="The home postcode of each person or case, one per row.",
            example="SE13 7VC",
        ),
        Role(
            name="count",
            description="How many people are in the group on that row.",
            example="12",
            amount=True,
        ),
    ),
    input_modes=(
        InputMode(
            name="postcodes",
            description="One row per person, with their group and home postcode.",
            roles=("group", "postcode"),
        ),
        InputMode(
            name="group_counts",
            description="One row per group, with a count of people.",
            roles=("group", "count"),
            aggregated=True,
        ),
        InputMode(
            name="people",
            description="One row per person, with their group and no location.",
            roles=("group",),
        ),
    ),
    options=(
        SUPPRESS_BELOW,
        POSTCODE_LOOKUP,
        Option(
            name="characteristic",
            label=LABELS["characteristic"],
            description="What the column of groups holds.",
            default=ETHNIC_GROUP.id,
            choices=tuple(
                OptionChoice(item.id, item.label) for item in CHARACTERISTICS.values()
            ),
        ),
        Option(
            name="groups",
            label=LABELS["groups"],
            description=(
                "Which census group each of your own labels belongs to, as "
                "your label to census group, or for age to an age or a band "
                "such as 18+. Labels left out are matched by their wording."
            ),
            default=None,
            private=True,
        ),
        Option(
            name="catchment",
            label=LABELS["catchment"],
            description=(
                "The area you serve: a list of local authority names or codes, or "
                "of wider areas such as Kent, "
                "or 'England', 'Wales' or 'England and Wales'. With postcodes "
                "it can be left empty, and the analysis uses the local authorities "
                "where most of your people live. Without postcodes it must be "
                "given."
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
        Option(
            name="under_represented_below",
            label=LABELS["under_represented_below"],
            description=(
                "A group is under-represented when its share of your people "
                "is below this fraction of its share of residents."
            ),
            default=0.8,
        ),
    ),
    coverage=EVERYWHERE,
    has_map=False,
)

# The caveats every result gives, either side of the one about residents.
GAP_CAVEAT = (
    "A gap is not proof of a barrier. Groups differ in age and in need, so a "
    "service for older people, say, will not match all residents."
)
CHANCE_CAVEAT = "With few people, a gap between two shares can be chance."

CHART = Chart(
    id="people_against_residents",
    title="Your people and the residents of your area, by group",
    table="by_group",
    category_column="group",
    series=(
        ChartSeries("share_of_people", "Your people", "percent"),
        ChartSeries("share_of_residents", "Residents", "percent"),
    ),
)


@dataclass(frozen=True)
class _Residents:
    """Residents by group in every local authority, from the census."""

    names: dict[str, str]
    counts: dict[str, tuple[float, ...]]
    note: str | None = None


@dataclass(frozen=True)
class _Catchment:
    """The area the charity serves, as a set of local authorities."""

    codes: tuple[str, ...]
    label: str
    reason: str


def run(analysis_input: AnalysisInput) -> AnalysisResult:
    """Run the analysis. Use :func:`uk_open_data.analyses.run_analysis` to call it."""
    options = analysis_input.options
    threshold = read_threshold(options)
    cut = _cut(options)
    min_share = read_min_share(options)
    characteristic = _characteristic(options)
    by_hand = _by_hand(options, characteristic)
    trail = Trail()
    residents = _load_residents(characteristic, trail)
    mode = analysis_input.mode.name
    labels = analysis_input.values["group"]
    if mode == "group_counts":
        weights = _weights(analysis_input.values["count"])
    else:
        weights = [1] * len(labels)
    supplied = sum(weights)
    placed = None
    if mode == "postcodes":
        placed = find_postcodes(
            analysis_input.values["postcode"],
            use_postcode_table(options),
            trail,
            LOCAL_AUTHORITY,
        )
    places = None if placed is None else placed.codes
    wanted = options.get("catchment")
    catchment = _catchment(wanted, residents, places, weights, min_share)
    note_wider_areas(trail, wanted, residents.names)
    if places is not None:
        weights = _keep_catchment(places, weights, catchment)
    groups = _count_groups(labels, weights, characteristic, by_hand, threshold)
    # Nothing that counts people is written until the totals that would give
    # away a few people left out are known.
    privacy = _left_out(groups, sum(weights), placed, threshold)
    if placed is not None:
        note_placed(placed, trail, privacy)
        _note_catchment(placed.found, sum(weights), catchment, privacy, trail)
    _note_groups(groups, privacy, trail)
    people, not_matched = groups.people, groups.not_matched
    lived = _residents_of(catchment, residents, groups.compared)
    if characteristic is AGE:
        _note_ages(groups.compared, trail)
    hide = cells_to_hide(people, threshold)
    rows = _group_rows(groups.compared, people, lived, hide, cut)
    figures = _figures(
        supplied,
        sum(weights),
        people,
        not_matched,
        lived,
        rows,
        privacy,
        characteristic.residents_label,
    )
    trail.hidden += sum(hide)
    trail.hidden += sum(figure.suppressed for figure in figures)
    trail.working.append(
        Step(
            title="Set your people against residents",
            detail=(
                f"Area: {catchment.label}. {catchment.reason} It had "
                f"{round(sum(lived)):,} {characteristic.residents} in "
                "the census. For each "
                "group, its share of your people was divided by its share of "
                "residents. A group is under-represented when the result is "
                f"below {cut}."
            ),
        )
    )
    trail.working.append(
        Step(
            title="Hid small counts",
            detail=(
                f"Counts from 1 to {threshold - 1} for a group, or of people "
                "left out, were hidden, along with anything that would let "
                f"them be worked out. {trail.hidden} cells or figures were "
                "hidden."
            ),
        )
    )
    return AnalysisResult(
        analysis_id=ANALYSIS_ID,
        analysis_version=ANALYSIS_VERSION,
        package_version=uk_open_data.__version__,
        run_on=date.today().isoformat(),
        input_mode=mode,
        figures=tuple(figures),
        tables=(_group_table(rows),),
        map=None,
        working=tuple(trail.working),
        choices=(
            *trail.choices,
            *_choices(characteristic, groups.compared, catchment, cut, threshold),
        ),
        checks=_checks(mode, characteristic, groups.compared, catchment),
        caveats=(
            GAP_CAVEAT,
            characteristic.residents_caveat,
            CHANCE_CAVEAT,
            characteristic.caveat,
        ),
        warnings=tuple(trail.warnings),
        sources=tuple(trail.sources),
        privacy=_privacy(threshold, trail),
        charts=(CHART,),
        answer=_answer(rows),
        key_figures=shown_first(figures, KEY_FIGURES),
    )


# --- options ---------------------------------------------------------------


def _cut(options: dict[str, Any]) -> float:
    """Read and check the fraction below which a group is under-represented."""
    value = options.get("under_represented_below")
    if isinstance(value, bool) or not isinstance(value, int | float):
        msg = f"{said('under_represented_below')} must be a number."
        raise AnalysisInputError(msg, option="under_represented_below")
    if not 0 < value <= 1:
        msg = (
            f"{said('under_represented_below')} must be above 0 and no more "
            "than 1, for example 0.8 for four fifths."
        )
        raise AnalysisInputError(msg, option="under_represented_below")
    return float(value)


def _characteristic(options: dict[str, Any]) -> _Characteristic:
    """Read and check what the group column holds."""
    wanted = options.get("characteristic")
    if not isinstance(wanted, str) or wanted not in CHARACTERISTICS:
        msg = f"{said('characteristic')} must be one of: {', '.join(CHARACTERISTICS)}."
        raise AnalysisInputError(msg, option="characteristic")
    return CHARACTERISTICS[wanted]


def _by_hand(
    options: dict[str, Any], characteristic: _Characteristic
) -> dict[str, str]:
    """Read the labels a person matched to census groups themselves.

    For age, each label is given an age or a band of ages, such as "18+".

    Returns:
        Label, tidied, to census group name, or to the ages given.
    """
    given = options.get("groups")
    if given is None:
        return {}
    known = {key.casefold(): key for key in characteristic.keys}
    if characteristic is AGE:
        allowed = "an age or a band of ages, such as 18-24, 65+ or Under 18"
        wrong_entries = "do not give an age or a band of ages"
    else:
        allowed = f"one of: {', '.join(characteristic.keys)}"
        wrong_entries = (
            f"do not name a census group. The groups are: "
            f"{', '.join(characteristic.keys)}"
        )
    if not isinstance(given, Mapping) or not all(
        isinstance(label, str) and isinstance(group, str)
        for label, group in given.items()
    ):
        msg = f"{said('groups')} must map each of your labels to {allowed}."
        raise AnalysisInputError(msg, option="groups")
    named = [
        (_tidy(label), _named_group(group, characteristic, known))
        for label, group in given.items()
    ]
    wrong = sum(1 for _, group in named if not group)
    if wrong:
        msg = f"{wrong} entries in {said('groups')} {wrong_entries}."
        raise AnalysisInputError(msg, option="groups")
    return dict(named)


def _named_group(
    group: str, characteristic: _Characteristic, known: dict[str, str]
) -> str:
    """The census group a person named, or the ages they gave, or "" for neither."""
    if characteristic is AGE:
        return group.strip() if _read_ages(group) else ""
    return known.get(group.strip().casefold(), "")


# --- residents -------------------------------------------------------------


def _load_residents(characteristic: _Characteristic, trail: Trail) -> _Residents:
    """Load residents by group for every local authority in England and Wales."""
    used_for = f"Residents by {characteristic.label.lower()}, for comparison."
    source = nomis_table(characteristic.dataset, used_for)
    try:
        residents = _read_kept(characteristic)
    except (KeyError, TypeError, ValueError) as error:
        msg = (
            "The census figures kept on this machine could not be read. Fetch "
            "them again with uk_open_data.analyses.who_we_miss.download_residents()."
        )
        raise AnalysisInputError(msg) from error
    if residents is not None:
        if residents.note is not None:
            source = kept_copy(source, residents.note)
        where = KEPT_COPY_USED
    else:
        try:
            residents = _fetch_residents(characteristic.id)
        except ValueError as error:
            msg = f"The census figures could not be loaded from Nomis. {error}"
            raise AnalysisInputError(msg) from error
        where = "Fetched from Nomis."
    residents, moved = _in_todays_codes(residents)
    trail.sources.append(source)
    trail.working.append(
        Step(
            title="Loaded the census figures",
            detail=(
                f"Residents by {characteristic.label.lower()} in "
                f"{len(residents.counts)} local authorities in England and "
                f"Wales. From {source.name}. {where}"
            ),
        )
    )
    note_moved_codes(trail, moved, "census figures")
    return residents


def _in_todays_codes(residents: _Residents) -> tuple[_Residents, int]:
    """Move residents given by older council codes to today's.

    The residents of councils that merged are added up, group by group. Where
    the figures also list a council under today's code, that one is used, so
    nothing is counted twice.

    Returns:
        The residents under today's codes, and how many older codes they gave.
    """
    given = residents.counts
    moved = sum(1 for code in given if retired(code))
    if not moved:
        return residents, 0
    names = local_authorities()
    counts: dict[str, tuple[float, ...]] = {}
    named: dict[str, str] = {}
    for code, today in todays_codes(given).items():
        by_group = given[code]
        before = counts.get(today, (0.0,) * len(by_group))
        counts[today] = tuple(a + b for a, b in zip(before, by_group, strict=True))
        named[today] = residents.names.get(today) or names.get(
            today, residents.names[code]
        )
    return replace(residents, names=named, counts=counts), moved


@lru_cache(maxsize=8)
def _fetch_residents(characteristic_id: str) -> _Residents:
    """Fetch residents by group from Nomis, once per process.

    The groups are found by the names Nomis gives them, not by code, so the
    figures cannot be put under the wrong name.

    Raises:
        ValueError: If the table has no count by local authority, or does not
            name every group the analysis expects.
    """
    characteristic = CHARACTERISTICS[characteristic_id]
    name_column = f"{characteristic.dimension}_name"
    wanted = ("geography_code", "geography_name", name_column, "obs_value")
    query: dict[str, Any] = {
        "time": "latest",
        "measures": COUNT_MEASURE,
        "select": list(wanted),
    }
    if characteristic.categories:
        query[characteristic.dimension] = characteristic.categories
    loaded = load_ons(characteristic.dataset, geography_type="LAD", **query)
    frame = nw.from_native(loaded, eager_only=True)
    if any(name not in frame.columns for name in wanted):
        msg = "The table has no count of each group for each local authority."
        raise ValueError(msg)
    # For each local authority and group: the group's own row when Nomis has
    # one, and the sum of its detailed rows when not.
    own: dict[tuple[str, int], float] = {}
    detailed: defaultdict[tuple[str, int], float] = defaultdict(float)
    names: dict[str, str] = {}
    found: set[int] = set()
    columns = [frame[name].to_list() for name in wanted]
    for code, name, category, value in zip(*columns, strict=True):
        key = str(code)
        head, _, rest = str(category).partition(":")
        position = _group_position(characteristic, head)
        if key[:1] not in COUNTRIES.values() or position is None or is_blank(value):
            continue
        names[key] = str(name)
        found.add(position)
        if rest:
            detailed[key, position] += float(value)
        else:
            own[key, position] = float(value)
    if len(found) != len(characteristic.groups):
        msg = "The table does not name every group this analysis compares."
        raise ValueError(msg)
    positions = range(len(characteristic.groups))
    return _Residents(
        names=names,
        counts={
            code: tuple(own.get((code, i), detailed[code, i]) for i in positions)
            for code in names
        },
    )


def _group_position(characteristic: _Characteristic, census_name: str) -> int | None:
    """Return which group a census category name belongs to, or None."""
    tidy = census_name.strip().casefold()
    for position, group in enumerate(characteristic.groups):
        if tidy.startswith(group.census_prefix.casefold()):
            return position
    return None


def _read_kept(characteristic: _Characteristic) -> _Residents | None:
    """Read the census figures kept on this machine, or None when none are."""
    kept = read_kept(RESIDENTS_FOLDER, characteristic.id, RESIDENTS_FILE_FORMAT)
    if kept is None:
        return None
    if kept["groups"] != list(characteristic.keys):
        raise ValueError("wrong groups")
    size = len(characteristic.groups)
    counts = {
        str(code): tuple(float(kept_count) for kept_count in by_group)
        for code, _, by_group in kept["residents"]
    }
    if any(len(by_group) != size for by_group in counts.values()):
        raise ValueError("wrong number of groups")
    return _Residents(
        names={str(code): str(name) for code, name, _ in kept["residents"]},
        counts=counts,
        note=kept["note"],
    )


def residents_path(characteristic: str = ETHNIC_GROUP.id) -> Path | None:
    """Return where census figures are kept on this machine, or None.

    Args:
        characteristic: The id of one of ``CHARACTERISTICS``, such as ``sex``.
    """
    path = kept_file(RESIDENTS_FOLDER, characteristic)
    return path if characteristic in CHARACTERISTICS and path.is_file() else None


def keep_residents(
    characteristic: str,
    residents: Iterable[tuple[str, str, Mapping[str, float]]],
    note: str,
) -> Path:
    """Keep residents by group on this machine, so the analysis does not fetch them.

    The analysis reads the copy instead of asking Nomis, so a server or a
    demonstration works without the network. The copy lives in the data folder
    (see :func:`uk_open_data.postcodes.offline.data_dir`).

    Args:
        characteristic: The id of one of ``CHARACTERISTICS``, such as ``sex``.
        residents: Local authority code, name, and residents by group, one per
            local authority. The groups are named as the analysis names them, for
            example ``{"Asian": 100, "Black": 80, ...}``.
        note: Where the figures came from, in a few words. It is shown with
            the source in every result that uses the copy.

    Returns:
        The path of the file written.

    Raises:
        ValueError: If the characteristic is unknown, or a local authority
            does not have a count for every group.
    """
    chosen = _known(characteristic)
    rows = []
    for code, name, by_group in residents:
        if set(by_group) != set(chosen.keys):
            msg = f"Every local authority needs a count for: {', '.join(chosen.keys)}."
            raise ValueError(msg)
        rows.append([code, name, [by_group[key] for key in chosen.keys]])
    content = {
        "characteristic": chosen.id,
        "dataset": chosen.dataset,
        "groups": list(chosen.keys),
        "residents": rows,
    }
    return write_kept(RESIDENTS_FOLDER, chosen.id, RESIDENTS_FILE_FORMAT, note, content)


def download_residents(characteristic: str = ETHNIC_GROUP.id) -> Path:
    """Fetch residents by group from Nomis and keep them on this machine.

    Run this once when a server is built. Only public figures are fetched.

    Args:
        characteristic: The id of one of ``CHARACTERISTICS``, such as ``sex``.

    Returns:
        The path of the file written.

    Raises:
        ValueError: If the characteristic is unknown, or Nomis does not return
            a count of each group for each local authority.
    """
    chosen = _known(characteristic)
    clear_residents_cache()
    fetched = _fetch_residents(chosen.id)
    residents = (
        (code, fetched.names[code], dict(zip(chosen.keys, counts, strict=True)))
        for code, counts in fetched.counts.items()
    )
    note = f"fetched from Nomis on {date.today().isoformat()}."
    return keep_residents(chosen.id, residents, note)


@_caches.register
def clear_residents_cache() -> None:
    """Forget the census figures fetched earlier in this process."""
    _fetch_residents.cache_clear()


def _known(characteristic: str) -> _Characteristic:
    """Return a characteristic by its id, or say which ones there are."""
    if characteristic not in CHARACTERISTICS:
        msg = (
            f"No characteristic called '{characteristic}'. Known ones: "
            f"{', '.join(CHARACTERISTICS)}."
        )
        raise ValueError(msg)
    return CHARACTERISTICS[characteristic]


# --- reading the input -----------------------------------------------------


def _weights(counts: list[Any]) -> list[int]:
    """Read the count column, so each row stands for that many people."""
    weights = [to_count(raw) for raw in counts]
    bad = [row for row, weight in enumerate(weights, start=1) if weight is None]
    if bad:
        raise AnalysisInputError(bad_counts(bad, NOT_A_COUNT), role="count")
    return [weight or 0 for weight in weights]


def _tidy(label: Any) -> str:
    """Return a label in lower case with single spaces."""
    return " ".join(str(label).casefold().split())


def _match(label: str, characteristic: _Characteristic) -> str | None:
    """Match one of a charity's own labels to a census group by its wording.

    A label that names two groups, such as "White and Black Caribbean", is
    Mixed. A label that names none is Other when it says "other", and is not
    matched when it does not.
    """
    found = re.findall(r"[a-z]+", label)
    if characteristic is DISABILITY:
        return _match_disability(found)
    words = frozenset(found)
    if not words or words & NOT_KNOWN:
        return None
    named = [group.key for group in characteristic.groups if words & group.words]
    if len(named) == 1:
        return named[0]
    if characteristic is not ETHNIC_GROUP:
        return None
    if named:
        return "Mixed"
    return "Other" if "other" in words else None


def _disability_wording(found: list[str]) -> list[str]:
    """A label's words, without two that would be misread.

    - A "limited" the census would not have used. It is kept at the end of a
      label, before "a" or after a negation, as in "Limited a lot" or "Not
      limited by my condition", and dropped from "Limited English".
    - The "known" of "No known disability", the code HESA and UCAS use for a
      person not disabled. Any other "known", as in "No known physical
      disability" or "Disability not known", is kept and leaves the label
      unmatched.
    """
    padded = ["", *found, ""]
    return [
        word
        for before, word, after in zip(padded, padded[1:], padded[2:], strict=False)
        if (word != "limited" or after in ("", "a") or before in NEGATIONS)
        and (word != "known" or before != "no" or after not in DISABLED_WORDS)
    ]


def _match_disability(found: list[str]) -> str | None:
    """Match the words of a label to a disability group, or None when unclear.

    A negation turns a word for disability round when only words in
    :data:`BETWEEN` stand between them. A negation further back, a label that
    says both yes and no, or a "no" to something else leaves it unclear.
    """
    found = _disability_wording(found)
    words = frozenset(found)
    if words & DISABILITY_NOT_KNOWN:
        return None
    text = f" {' '.join(found)} "
    if any(no in text for no in (*ENDS_NO, *WELSH_NO)) and SAYS_YES.search(text):
        return None
    if (
        text.endswith(ENDS_NO)
        or NOT_AT_ALL in text
        or NO_CONDITION.fullmatch(text)
        or (words & DISABLED_WORDS and text.endswith(WELSH_NO))
    ):
        return "Not disabled"
    # Whether a negation has been read, whether it was the last word read that
    # is not a small one, and whether it turned a word for disability round.
    negated = just_before = turned = False
    for word in found:
        if word in DISABLED_WORDS:
            if negated and not just_before:
                return None
            turned = negated
        elif word not in BETWEEN:
            just_before = word in NEGATIONS
            negated = negated or just_before
    if turned:
        return "Not disabled"
    if words & {"no", "none"}:
        return None
    return "Disabled" if words & (DISABLED_WORDS | {"yes"}) else None


@dataclass(frozen=True)
class _Compared:
    """A group the run compares: its name and the census groups it is made of.

    For ethnic group, sex and disability, each is one census group. For age,
    each is one of the charity's own bands, made of single years of age.
    """

    name: str
    positions: tuple[int, ...]


@dataclass(frozen=True)
class _Ages:
    """The ages a label gives: a band, or one person's exact age."""

    youngest: int
    oldest: int
    exact: bool = False


@dataclass(frozen=True)
class _Groups:
    """People counted by the groups compared, and the people matched to none."""

    compared: tuple[_Compared, ...]
    people: list[int]
    not_matched: int
    blank: int
    labels: int
    set_by_hand: int
    # What the person should know about how their labels were read.
    warnings: tuple[str, ...]

    @property
    def matched(self) -> int:
        """The people matched to a group. The shares are of these people."""
        return sum(self.people)


def _count_groups(
    labels: list[Any],
    weights: list[int],
    characteristic: _Characteristic,
    by_hand: dict[str, str],
    threshold: int,
) -> _Groups:
    """Count people by the groups compared, in census order or by age.

    Nothing is written yet: see :func:`_note_groups`.

    Raises:
        AnalysisInputError: If too few people are matched to a group, or two
            age bands overlap.
    """
    per_label: Counter[str] = Counter()
    blank = 0
    for label, weight in zip(labels, weights, strict=True):
        if not weight:
            continue
        if is_blank(label):
            blank += weight
        else:
            per_label[_tidy(label)] += weight
    warnings: tuple[str, ...] = ()
    if characteristic is AGE:
        compared, group_of, warnings = _age_groups(per_label, by_hand)
    else:
        compared = tuple(
            _Compared(key, (i,)) for i, key in enumerate(characteristic.keys)
        )
        group_of = {
            label: by_hand.get(label) or _match(label, characteristic)
            for label in per_label
        }
    counts: Counter[str] = Counter()
    not_matched = blank
    for label, people in per_label.items():
        group = group_of[label]
        if group is None:
            not_matched += people
        else:
            counts[group] += people
    if sum(counts.values()) < threshold:
        msg = _too_few_matched(not_matched, threshold)
        raise AnalysisInputError(msg, role="group")
    set_by_hand = sum(1 for label in per_label if label in by_hand)
    people = [counts[group.name] for group in compared]
    return _Groups(
        compared, people, not_matched, blank, len(per_label), set_by_hand, warnings
    )


def _age_groups(
    labels: Iterable[str], by_hand: dict[str, str]
) -> tuple[tuple[_Compared, ...], dict[str, str | None], tuple[str, ...]]:
    """The bands a charity's labels give, the band each label goes in, and
    warnings about how the labels were read.

    An exact age goes in the band that holds it. When no band holds it, it
    goes in the census's broad band that does, cut to the ages the labels'
    bands leave, so with no bands at all exact ages go in the broad bands. A
    label that gives no age goes in none. An age one band ends at and the next
    starts at, as in "18-25" and "25-35", goes in the later band.

    Raises:
        AnalysisInputError: If two bands overlap by more than that one age.
    """
    ages = {label: _read_ages(by_hand.get(label, label)) for label in labels}
    bands = sorted(
        {
            (read.youngest, read.oldest)
            for read in ages.values()
            if read and not read.exact
        }
    )
    ending = [
        earlier
        for earlier, later in pairwise(bands)
        if later[0] == earlier[1] > earlier[0]
    ]
    bands = [
        (youngest, oldest - 1) if (youngest, oldest) in ending else (youngest, oldest)
        for youngest, oldest in bands
    ]
    for earlier, later in pairwise(bands):
        if later[0] <= earlier[1]:
            msg = (
                f"Two of your age groups overlap: {_ages_text(*earlier)} and "
                f"{_ages_text(*later)}. Each age must be in one group. Use "
                f"{said('groups')} to put a label in another group."
            )
            raise AnalysisInputError(msg, role="group")
    exact = {read.youngest for read in ages.values() if read and read.exact}
    for gap in _gaps(
        age for youngest, oldest in bands for age in range(youngest, oldest + 1)
    ):
        if exact.intersection(gap):
            bands += [
                (max(youngest, gap[0]), min(oldest, gap[-1]))
                for youngest, oldest in BROAD_BANDS
                if youngest <= gap[-1] and oldest >= gap[0]
            ]
    bands.sort()
    compared = tuple(
        _Compared(
            f"Aged {_ages_text(youngest, oldest)}", tuple(range(youngest, oldest + 1))
        )
        for youngest, oldest in bands
    )
    # The bands do not overlap, and each label's band is one of them, so the
    # band that holds a label's youngest age is the one it goes in.
    band_at = {age: group.name for group in compared for age in group.positions}
    group_of = {
        label: band_at.get(read.youngest) if read else None
        for label, read in ages.items()
    }
    dates = any(read is None and _DATE.fullmatch(label) for label, read in ages.items())
    return compared, group_of, _reading_warnings(ending, dates)


def _reading_warnings(ending: list[tuple[int, int]], dates: bool) -> tuple[str, ...]:
    """Warn of ages counted in the later of two bands, and of labels that are dates.

    No label is repeated, as the result may not repeat one.
    """
    warnings = []
    if ending:
        moved = names(
            [
                f"{_ages_text(youngest, oldest)} is compared as "
                f"{_ages_text(youngest, oldest - 1)}"
                for youngest, oldest in ending
            ]
        )
        warnings.append(
            "Some of your age groups end at the age the next one starts, so that "
            f"age is counted in the later group: {moved}."
        )
    if dates:
        warnings.append(
            "Some of your labels look like dates, and match no age. A spreadsheet "
            "can turn an age band such as 5-9 into a date, so save the bands as "
            f"text and run again, or use {said('groups')}. If they are dates of "
            "birth, work out each person's age first."
        )
    return tuple(warnings)


def _read_ages(label: str) -> _Ages | None:
    """Read a whole label as the ages it gives, or None when it gives none.

    "Under 18" is 0 to 17, and "Up to 16" and "16 and under" are 0 to 16.
    "65+", "65 and over" and "Over 65" are 65 and over,
    as forms mean by "over 65". Ages above 100 are 100 and over, as the census
    counts them. A bare number, such as "34", is one person's exact age. Runs
    of spaces are read as one, so a long label cannot make matching slow.
    """
    text = _tidy(label)
    for reader, ages in _BAND_READERS:
        read = reader.fullmatch(text)
        if read:
            numbers = (int(number) for number in read.groups() if number)
            youngest, oldest = (min(age, OLDEST) for age in ages(*numbers))
            return _Ages(youngest, oldest) if 0 <= youngest <= oldest else None
    exact = _EXACT_AGE.fullmatch(text)
    if exact is None:
        return None
    age = min(int(exact.group(1)), OLDEST)
    return _Ages(age, age, exact=True)


def _ages_text(youngest: int, oldest: int) -> str:
    """Write a band of ages as the result names it, such as "18 to 24"."""
    if oldest >= OLDEST:
        return f"{youngest} and over"
    if youngest == 0:
        return f"under {oldest + 1}"
    if youngest == oldest:
        return str(youngest)
    return f"{youngest} to {oldest}"


def _note_groups(groups: _Groups, privacy: LeftOut, trail: Trail) -> None:
    """Write how many people were matched to a census group."""
    not_matched = privacy.count(groups.not_matched)
    with_no_label = f", {privacy.count(groups.blank)} of them with no label"
    # The people whose label matched nothing would be the rest.
    if groups.blank >= privacy.threshold and is_small(
        groups.not_matched - groups.blank, privacy.threshold
    ):
        with_no_label = ""
    trail.working.append(
        Step(
            title="Matched your labels to census groups",
            detail=(
                f"{groups.labels} distinct labels. {groups.set_by_hand} were set "
                f"in {said('groups')} and the rest were matched by their "
                f"wording. {groups.matched} people were matched to a group and "
                f"{not_matched} were not{with_no_label}."
            ),
            rows_in=privacy.total(groups.matched + groups.not_matched),
            rows_out=groups.matched,
        )
    )
    if groups.not_matched:
        trail.warnings.append(
            f"{sentence_case(not_matched)} people have no label, or a label "
            "that matched no census group. They are left out of the shares. "
            f"Use {said('groups')} to say which group a label belongs to."
        )
    trail.warnings.extend(groups.warnings)
    if groups.matched < FEW_PEOPLE:
        trail.warnings.append(
            f"Fewer than {FEW_PEOPLE} people were matched to a group. With so "
            "few, a gap between two shares can be chance."
        )


def _too_few_matched(not_matched: int, threshold: int) -> str:
    """Say why too few people were matched: few were given, or few fitted."""
    check = (
        f"Check the column of groups, {said('characteristic')} and {said('groups')}."
    )
    if not_matched < threshold:
        return (
            f"Fewer than {threshold} people could be matched to a census "
            "group, which is too few to give figures that do not point at "
            f"individuals. {check}"
        )
    return (
        f"{not_matched} people have no label, or a label that matched no "
        f"census group, so too few are left to give figures. {check}"
    )


# --- the catchment ---------------------------------------------------------


def _catchment(
    wanted: Any,
    residents: _Residents,
    places: list[str | None] | None,
    weights: list[int],
    min_share: float,
) -> _Catchment:
    """Work out the area served, from the option or from where people live."""
    if wanted is not None:
        codes, label = named_areas(wanted, residents.names, "census figures")
        return _Catchment(codes, label, "You gave the area.")
    if places is None:
        msg = (
            f"Fill in {said('catchment')}: a list of local authority names or "
            "codes, or of wider areas such as Kent, or 'England', 'Wales' or "
            "'England and Wales'. Without "
            "postcodes the analysis cannot work it out."
        )
        raise AnalysisInputError(msg, option="catchment")
    per_authority: Counter[str] = Counter()
    for place, weight in zip(places, weights, strict=True):
        if place in residents.counts:
            per_authority[place] += weight
    total = sum(per_authority.values())
    chosen = sorted(
        code for code, n in per_authority.items() if total and n / total >= min_share
    )
    if not chosen:
        return _Catchment(
            codes=tuple(sorted(residents.counts)),
            label=EVERYWHERE,
            reason=(
                f"No local authority holds as much as {min_share:.0%} of the "
                "people located, so the whole of England and Wales is used."
            ),
        )
    return _Catchment(
        codes=tuple(chosen),
        label=", ".join(residents.names[code] for code in chosen),
        reason=(
            f"Each of these local authorities holds at least {min_share:.0%} "
            "of the people located."
        ),
    )


def _keep_catchment(
    places: list[str | None],
    weights: list[int],
    catchment: _Catchment,
) -> list[int]:
    """Give no weight to people who live outside the catchment.

    Nothing is written yet: see :func:`_note_catchment`.
    """
    inside = set(catchment.codes)
    return [
        weight if place in inside else 0
        for place, weight in zip(places, weights, strict=True)
    ]


def _left_out(
    groups: _Groups, inside: int, placed: Placed | None, threshold: int
) -> LeftOut:
    """Decide which totals to hide, so a few people left out cannot be found.

    From the people matched to a group out: those matched to none, then, with
    postcodes, those who live outside the area you serve and the rows that
    could not be placed at all.
    """
    left_out: tuple[tuple[int, ...], ...] = ((groups.not_matched,),)
    if placed is not None:
        left_out += ((placed.found - inside,), *placed.left_out)
    return hide_totals(groups.matched, left_out, threshold)


def _note_catchment(
    located: int,
    inside: int,
    catchment: _Catchment,
    privacy: LeftOut,
    trail: Trail,
) -> None:
    """Write how many of the people located live in the catchment."""
    outside = sentence_case(privacy.count(located - inside))
    shown = privacy.total(located)
    of_the = "of the" if shown is None else f"of the {shown}"
    detail = (
        f"{inside} {of_the} people located live in {catchment.label}. The "
        "rest are left out, because they are set against the residents of the "
        "area you serve."
    )
    if privacy.total(inside) is None:
        detail = (
            f"{outside} {of_the} people located live outside "
            f"{catchment.label}. They are left out, because your people are "
            "set against the residents of the area you serve."
        )
    trail.working.append(
        Step(
            title="Kept the people who live in the area you serve",
            detail=detail,
            rows_in=shown,
            rows_out=privacy.total(inside),
        )
    )
    if inside < located:
        trail.warnings.append(
            f"{outside} people live outside the area you serve, or in a local "
            "authority the census figures do not list (for example one whose "
            "boundary has changed), and are left out. Change "
            f"{said('catchment')} to include them."
        )


def _residents_of(
    catchment: _Catchment, residents: _Residents, compared: tuple[_Compared, ...]
) -> list[float]:
    """Total the catchment's residents in each group compared."""
    if not catchment.codes:
        msg = (
            f"The census figures list no local authority in {catchment.label}. "
            f"Check {said('catchment')}."
        )
        raise AnalysisInputError(msg, option="catchment")
    by_census_group = [
        sum(column)
        for column in zip(
            *(residents.counts[code] for code in catchment.codes), strict=True
        )
    ]
    return [
        sum(by_census_group[position] for position in group.positions)
        for group in compared
    ]


def _note_ages(compared: tuple[_Compared, ...], trail: Trail) -> None:
    """Write which ages were compared, and which residents were left out."""
    gaps = [
        _ages_text(gap[0], gap[-1])
        for gap in _gaps(position for group in compared for position in group.positions)
    ]
    left_out = (
        f"Residents aged {names(gaps)} are left out, as none of your groups "
        "covers them."
        if gaps
        else "Your groups cover every age, so every resident is compared."
    )
    trail.working.append(
        Step(
            title="Compared these ages",
            detail=(
                f"{len(compared)} age groups are compared, each against the "
                f"residents of the same ages. {left_out}"
            ),
        )
    )


def _gaps(covered: Iterable[int]) -> list[list[int]]:
    """The runs of ages, youngest first, that ``covered`` leaves out."""
    held = set(covered)
    gaps: list[list[int]] = []
    for age in (age for age in range(OLDEST + 1) if age not in held):
        if gaps and gaps[-1][-1] == age - 1:
            gaps[-1].append(age)
        else:
            gaps.append([age])
    return gaps


# --- the table and figures -------------------------------------------------


def _group_rows(
    compared: tuple[_Compared, ...],
    people: list[int],
    lived: list[float],
    hide: list[bool],
    cut: float,
) -> list[dict[str, Any]]:
    """Build one row per group compared."""
    rows = []
    for i, key in enumerate(group.name for group in compared):
        share = percent(people[i], sum(people))
        share_of_residents = percent(lived[i], sum(lived))
        ratio = None
        if share is not None and share_of_residents:
            ratio = round(share / share_of_residents, 2)
        rows.append(
            {
                "group": key,
                "people": None if hide[i] else people[i],
                "share_of_people": None if hide[i] else share,
                "residents": round(lived[i]),
                "share_of_residents": share_of_residents,
                "representation": None if hide[i] else ratio,
                "under_represented": (
                    None if hide[i] or ratio is None else ratio < cut
                ),
                "suppressed": hide[i],
            }
        )
    return rows


def _group_table(rows: list[dict[str, Any]]) -> Table:
    """People and residents by census group."""
    return Table(
        id="by_group",
        title="Your people and the residents of your area, by group",
        columns=(
            "group",
            "people",
            "share_of_people",
            "residents",
            "share_of_residents",
            "representation",
            "under_represented",
            "suppressed",
        ),
        rows=rows,
    )


def _figures(
    supplied: int,
    considered: int,
    people: list[int],
    not_matched: int,
    lived: list[float],
    rows: list[dict[str, Any]],
    privacy: LeftOut,
    residents_label: str,
) -> list[Figure]:
    """Build the headline figures."""
    hidden = sum(1 for row in rows if row["suppressed"])
    note = ""
    if hidden:
        note = f"{hidden} groups have a hidden count and are not judged."
    return [
        privacy.figure("people_supplied", "People in the data you gave", supplied),
        privacy.figure(
            "people_in_catchment",
            "People set against the residents of the area you serve",
            considered,
            note=(
                "With postcodes, the people who live in the area you serve. "
                "Without, everyone in your data."
            ),
        ),
        Figure(
            "people_matched",
            "People matched to a census group",
            sum(people),
            "people",
            note="The shares below are of these people.",
        ),
        _not_matched_figure(not_matched, privacy.threshold),
        Figure(
            "residents",
            residents_label,
            round(sum(lived)),
            "people",
        ),
        Figure(
            "groups_under_represented",
            "Groups you reach less than their share of residents",
            sum(1 for row in rows if row["under_represented"]),
            "groups",
            note=note,
        ),
        *_shares_behind_the_answer(people, lived, rows),
    ]


def _not_matched_figure(not_matched: int, threshold: int) -> Figure:
    """The people matched to no group, a group left out like any other."""
    label = "People with no label, or one that matched no census group"
    if is_small(not_matched, threshold):
        return Figure(
            "people_not_matched",
            label,
            None,
            "people",
            note="Hidden to protect a small count.",
            suppressed=True,
        )
    return Figure("people_not_matched", label, not_matched, "people")


def _shares_behind_the_answer(
    people: list[int], lived: list[float], rows: list[dict[str, Any]]
) -> list[Figure]:
    """Give the two shares the answer quotes, so each has its exact value.

    They are the shares of the first group the answer names. Its count is
    shown, or the group would not be judged, so the exact shares give away
    nothing the table does not.
    """
    under = _under(rows)
    if not under or under[0]["people"] == 0:
        return []
    first = rows.index(under[0])
    group = under[0]["group"]
    return [
        Figure(
            "share_of_people_first_group",
            f"Share of your people in the first of those groups, {group}",
            under[0]["share_of_people"],
            "percent",
            exact=before_rounding(people[first], sum(people)),
        ),
        Figure(
            "share_of_residents_first_group",
            f"Share of residents in that group, {group}",
            under[0]["share_of_residents"],
            "percent",
            exact=before_rounding(lived[first], sum(lived)),
        ),
    ]


# --- what the person needs to know -----------------------------------------


def _answer(rows: list[dict[str, Any]]) -> str:
    """Name the groups reached less than their share of residents."""
    judged = [row for row in rows if row["under_represented"] is not None]
    under = _under(rows)
    against = f"Set against the people who live in {AREA}, you"
    hidden = sum(1 for row in rows if row["suppressed"])
    if not judged:
        return (
            f"No group can be set against the people who live in {AREA}: every "
            "count is hidden."
        )
    if not under:
        # Not "none of the groups": "None" is a label charities use for
        # disability, and the connector withholds a result that repeats one.
        answer = (
            f"{against} do not reach any of the {len(judged)} groups less than "
            "its share."
        )
    elif len(under) == 1:
        answer = f"{against} reach one group less than its share: {under[0]['group']}."
    else:
        answer = (
            f"{against} reach {len(under)} of the {len(judged)} groups less than their "
            f"share: {names([row['group'] for row in under])}."
        )
    answer += _shares_of_the_first(under) + _groups_with_nobody(under)
    if hidden == 1:
        answer += " One more group has a hidden count and is not judged."
    elif hidden:
        answer += f" {hidden} more groups have a hidden count and are not judged."
    return answer


def _under(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """List the groups reached less than their share, in the answer's order.

    A group with nobody may be one the charity does not record, so the
    groups it does reach come first.
    """
    return sorted(
        (row for row in rows if row["under_represented"]),
        key=lambda row: (row["people"] == 0, row["representation"]),
    )


def _shares_of_the_first(under: list[dict[str, Any]]) -> str:
    """Give the two shares of the first group named, when it has any people."""
    if not under or under[0]["people"] == 0:
        return ""
    first = under[0]
    subject = "It" if len(under) == 1 else f"The first, {first['group']},"
    # The count goes with the share, so a share that rests on a handful of
    # people is not read as a firm finding.
    return (
        f" {subject} is {number(first['people'])} of your people, "
        f"{number(first['share_of_people'])}%, against "
        f"{number(first['share_of_residents'])}% of the people who live there."
    )


def _groups_with_nobody(under: list[dict[str, Any]]) -> str:
    """Say which of the groups named have nobody in the data."""
    nobody = [row["group"] for row in under if row["people"] == 0]
    if not nobody:
        return ""
    if len(under) == 1:
        return " Nobody in your data is recorded in that group."
    return f" Nobody in your data is recorded as {names(nobody, last='or')}."


def _choices(
    characteristic: _Characteristic,
    compared: tuple[_Compared, ...],
    catchment: _Catchment,
    cut: float,
    threshold: int,
) -> tuple[Choice, ...]:
    """List the choices the analysis made."""
    return (
        Choice(
            id="characteristic",
            label="What people are grouped by",
            value=characteristic.label,
            reason="It is what you chose, or the usual choice if you chose nothing.",
            option="characteristic",
        ),
        Choice(
            id="groups",
            label="Groups compared",
            value=[group.name for group in compared],
            reason=characteristic.groups_reason,
            option="groups",
        ),
        Choice(
            id="catchment",
            label=LABELS["catchment"],
            value=catchment.label,
            reason=catchment.reason,
            option="catchment",
        ),
        Choice(
            id="under_represented_below",
            label="What counts as under-represented",
            value=cut,
            reason=(
                "A share of your people below four fifths of the share of "
                "residents is a common first test of a gap."
            ),
            option="under_represented_below",
        ),
        Choice(
            id="suppress_below",
            label="Smallest count shown",
            value=threshold,
            reason="Smaller counts could point at individuals, so they are hidden.",
            option="suppress_below",
        ),
    )


def _checks(
    mode: str,
    characteristic: _Characteristic,
    compared: tuple[_Compared, ...],
    catchment: _Catchment,
) -> tuple[Check, ...]:
    """List what a person must confirm before using the figures."""
    if mode == "group_counts":
        first = Check(
            id="counts_are_people",
            question="Does each count stand for people, with nobody counted twice?",
            why="The counts are added up as they are.",
        )
    else:
        first = Check(
            id="one_row_one_person",
            question="Does each row stand for one person?",
            why=(
                "Every row is counted once. If a person appears on several "
                "rows, for example once per visit, they are counted each time."
            ),
        )
    return (
        first,
        Check(
            id="labels_matched",
            question=(
                "Were your labels matched to the right groups: "
                f"{', '.join(group.name for group in compared)}?"
            ),
            why=(
                "Labels were matched by their wording, which can be wrong for "
                "codes and short forms. Labels that match no group are left "
                "out of every share. If a group is more common among them than "
                "among the people matched, its share comes out too low. Compare "
                f"the counts with your own, and set any label in {said('groups')}."
            ),
        ),
        *characteristic.checks,
        Check(
            id="self_described",
            question="Did people describe themselves?",
            why=(
                "The census records what people said about themselves. A "
                "group recorded by staff may not match it."
            ),
        ),
        Check(
            id="catchment",
            question=f"Is this the area you serve: {catchment.label}?",
            why=(
                "Your people are set against everyone who lives in this area. "
                "A different area has a different make-up."
            ),
        ),
        Check(
            id="period",
            question="Does the data cover the period you are reporting on?",
            why="The analysis cannot tell which dates the rows are from.",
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
            "A count is hidden when it is small and is about a group.",
            SECOND_COUNT_NOTE,
            LEFT_OUT_NOTE,
            "The result names census groups, or age bands in its own words, "
            "never the labels in your data.",
            "People matched to no group are left out of the shares, so their "
            "number is hidden when it is small, like any few people left out.",
            "The census figures are public counts and are shown in full.",
            "A second run with a different area gives a second set of "
            "counts. Publish one, because a small count can be worked out by "
            "taking one from the other.",
        ),
    )


ANALYSIS = Analysis(info=INFO, run=run)
