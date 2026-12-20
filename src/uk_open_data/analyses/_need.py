"""People in need by local authority, shared by the analyses that compare places.

A need measure says where its figures come from, which nations they cover and
what they count. The built-in measures come from Nomis, from MHCLG's
homelessness tables, from DESNZ's fuel poverty statistics, from DWP's
children in low income families, from UKHSA's childhood vaccinations, whose
figures for upper-tier councils are shared out to councils, and from ONS's
police recorded crime, whose figures for community safety partnerships are
shared out the same way. Figures are held
in memory once fetched, and can be kept as a file on this machine. The helpers
here also choose the local authorities an analysis compares and put them in
bands by need.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Any

import narwhals as nw
import requests

from uk_open_data import _caches, _http
from uk_open_data._frames import dicts_to_frame
from uk_open_data._kept import kept_file, read_kept, write_kept
from uk_open_data._nations import nations_label
from uk_open_data.analyses._answers import (
    ALL_RESIDENTS,
    CHILDREN_IN_LOW_INCOME_FAMILIES,
    CHILDREN_WITHOUT_MMR1,
    CHILDREN_WITHOUT_MMR2,
    HOUSEHOLDS_IN_NEED,
    IN_NEED,
    OFFENCES_RECORDED,
    PEOPLE_SEEKING_ASYLUM,
    NeedWords,
    names,
)
from uk_open_data.analyses._inputs import is_blank
from uk_open_data.analyses._labels import LABELS, said
from uk_open_data.analyses._model import AnalysisInputError, Source, Step
from uk_open_data.analyses._steps import (
    COUNTRIES,
    HOW_TO_NAME_A_PLACE,
    Trail,
    named_areas,
    note_moved_codes,
    place_key,
    places_by_key,
    plural,
    where_rows,
)
from uk_open_data.analyses.sources import (
    CENSUS_DEPRIVATION,
    CENSUS_OCCUPANCY,
    CENSUS_SEX,
    CENSUS_UNEMPLOYMENT,
    DESNZ_FUEL_POVERTY,
    DWP_CHILDREN_LOW_INCOME,
    HOME_OFFICE_ASYLUM_SUPPORT,
    KEPT_COPY_USED,
    MHCLG_HOMELESSNESS,
    ONS_LOCAL_AUTHORITY_LOOKUPS,
    ONS_POLICE_RECORDED_CRIME,
    UKHSA_CHILDHOOD_VACCINATIONS,
    WELSH_GOVERNMENT_HOMELESSNESS,
    kept_copy,
    nomis_table,
)
from uk_open_data.areas import (
    AREA_KINDS,
    CouncilPart,
    bring_forward,
    current_code,
    local_authorities,
    local_authority_lookup,
    retired,
    todays_codes,
)
from uk_open_data.asylum import api as asylum
from uk_open_data.crime import api as crime
from uk_open_data.fuel_poverty import api as fuel_poverty
from uk_open_data.homelessness import api as homelessness
from uk_open_data.homelessness import wales as homelessness_wales
from uk_open_data.low_income import api as low_income
from uk_open_data.ons import load_ons
from uk_open_data.vaccinations import api as vaccinations

DEFAULT_TOP = 10
MAX_TOP = 50
# The kind of area most need figures are for. Figures for a bigger area are
# shared out to the councils in it.
COUNCIL = "council"
# How a result names one area of a bigger kind, where its name says it badly.
# Every other kind is named by its own words, such as "police force area".
AREA_WORDS = {"county": "upper-tier council"}
# When people live in fewer than one in this many of the areas compared, the
# analysis suggests naming a smaller area.
FEW_AREAS = 10
# One local authority in this many is high need: the top quarter.
HIGH_NEED_ONE_IN = 4
NEED_BANDS = (
    "Lowest fifth",
    "Second fifth",
    "Middle fifth",
    "Fourth fifth",
    "Highest fifth",
)
# Filters a custom need cannot set: the analysis chooses the places and the
# columns, and reads every row, so no need is counted in part.
RESERVED_FILTERS = (
    "geography",
    "geography_type",
    "select",
    "recordlimit",
    "recordoffset",
)
# How Nomis refuses a table a person named: it is not there (Not Found, Gone),
# or Nomis does not take its filters (Bad Request).
TABLE_REFUSED = _http.GONE | {400}
# The Nomis code for a count, as opposed to a percentage.
COUNT_MEASURE = 20100
NEED_FOLDER = "need"
NEED_FILE_FORMAT = "kindtech-need-1"
# Figures by local authority: code, name and a count of people.
_Rows = tuple[tuple[str, str, float], ...]


@dataclass(frozen=True)
class Figures:
    """Need figures as fetched: a count for each area that has one.

    The areas are local authorities, or the bigger kind of area a measure's
    figures are for (:attr:`Measure.area`), until they are shared out.

    Attributes:
        rows: The code, name and count of each area.
        edition: The period the figures are for, such as "April to June
            2026", when the source publishes more than one. Empty when the
            source's own edition says it.
        missing: The code and name of each area the source lists with no
            figure, such as a council that sent none for the quarter.
    """

    rows: _Rows
    edition: str = ""
    missing: tuple[tuple[str, str], ...] = ()

    @property
    def names(self) -> dict[str, str]:
        """Every area listed, with a figure or without: code to name."""
        return {code: name for code, name, _ in self.rows} | dict(self.missing)


@dataclass(frozen=True)
class Measure:
    """A count of people in need by local authority, and where it comes from.

    Attributes:
        id: The name the need option takes, or ``custom``.
        label: What is counted, in a few words.
        source: The published source to cite.
        fetch: Fetches the figures afresh, with the period they are for and
            any local authority listed with no figure. It raises ValueError
            when what it fetched cannot be used.
        origin: Where the figures are fetched from, such as "Nomis", for the
            working and for the note of a kept copy.
        nations: The nations the figures cover, as letters: "E", "W" or both,
            the nations the analyses compare. Local authorities in other
            nations are left out.
        reason: Why the measure is a fair one to use.
        caveat: What to bear in mind about the figures.
        advice: What to check when the figures cannot be loaded.
        words: The words a result uses for what is counted: people in need,
            residents or households in need.
        edition: How a result cites the period the figures are for: a format
            with one ``{}`` for the period, such as ``"{} data. Official
            Statistics in Development"``.
        area: The kind of area the figures are for: ``"council"``, or a
            bigger one a council lies in, ``"county"``,
            ``"community_safety_partnership"`` or ``"police_force_area"``.
            Figures for a bigger area are shared out to the councils in it,
            by their residents.
        included_in: Areas the source counts in another's figures, as (the
            area, the area whose figures include it), such as the City of
            London in Hackney. When the figures give such an area no figure
            of its own, it takes its share of the other's figure, by
            residents. Only for figures of a bigger area.
    """

    id: str
    label: str
    source: Source
    fetch: Callable[[], Figures]
    origin: str
    nations: tuple[str, ...]
    reason: str
    caveat: str
    advice: str = ""
    words: NeedWords = IN_NEED
    edition: str = "{}"
    area: str = COUNCIL
    included_in: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if not self.nations or not set(self.nations) <= set(COUNTRIES.values()):
            msg = "A need measure covers England, Wales or both, as 'E' and 'W'."
            raise ValueError(msg)
        if self.area != COUNCIL and self.area not in AREA_KINDS:
            msg = (
                f"A need measure's figures are for '{COUNCIL}' or one of "
                f"{', '.join(AREA_KINDS)}, not '{self.area}'."
            )
            raise ValueError(msg)
        if self.included_in and self.area == COUNCIL:
            msg = (
                "Only a need measure of areas bigger than councils can share "
                "one area's figures with another it includes."
            )
            raise ValueError(msg)

    @property
    def covers(self) -> str:
        """The nations the figures cover, such as "England and Wales"."""
        return nations_label(self.nations)

    @property
    def covers_either(self) -> str:
        """The same, as "England or Wales", for a place in one of them."""
        return nations_label(self.nations, "or")


# What to check when a built-in Nomis need's figures cannot be loaded.
_NOMIS_ADVICE = (
    "Nomis may have moved or changed the table. Its tables are listed at "
    "https://www.nomisweb.co.uk/."
)


def nomis_measure(
    measure_id: str,
    label: str,
    dataset: str,
    filters: Mapping[str, Any],
    reason: str,
    caveat: str,
    nations: tuple[str, ...] = ("E", "W"),
    advice: str = _NOMIS_ADVICE,
    words: NeedWords = IN_NEED,
) -> Measure:
    """Describe a count that Nomis publishes by local authority as a need.

    The filters are turned into a query only when the figures are fetched, so
    filters a person gave that cannot be sent are reported as their mistake.
    Nomis's answers are held in memory: :func:`clear_need_cache` forgets them.
    """
    asked = dict(filters)
    return Measure(
        id=measure_id,
        label=label,
        source=nomis_table(dataset, f"{LABELS['need']}: {label}."),
        fetch=lambda: Figures(_fetch_need(dataset, json.dumps(asked, sort_keys=True))),
        origin="Nomis",
        nations=nations,
        reason=reason,
        caveat=caveat,
        advice=advice,
        words=words,
    )


# Census 2021 table RM024, economic activity status by sex by age. Status 2 is
# unemployed people who are not full-time students. Full-time students who
# were looking for work are status 4 and are not counted. Sex 1 is female and
# 2 is male. Ages 2 to 5 are the bands from 16 to 64.
_WORKING_AGE = (2, 3, 4, 5)
_NOT_STUDENTS = "not counting full-time students"
_CENSUS_REASON = "The census counts every local authority, with nothing hidden."


def _unemployed(measure_id: str, label: str, sexes: tuple[int, ...]) -> Measure:
    """Describe an unemployment measure from the 2021 Census."""
    return nomis_measure(
        measure_id=measure_id,
        label=f"{label}, {_NOT_STUDENTS}",
        dataset=CENSUS_UNEMPLOYMENT,
        filters={
            "c2021_eastat_7": 2,
            "c_sex": list(sexes),
            "c2021_age_7": list(_WORKING_AGE),
        },
        reason=_CENSUS_REASON,
        caveat=(
            "The need figures describe census day, 21 March 2021. Unemployment "
            "was affected by the pandemic then and has changed since. Full-time "
            "students who were looking for work are not counted."
        ),
    )


def council_measure(
    measure_id: str,
    label: str,
    source: Source,
    load: Callable[[], Any],
    column: str,
    period: str,
    origin: str,
    nations: tuple[str, ...],
    reason: str,
    caveat: str,
    advice: str,
    words: NeedWords = HOUSEHOLDS_IN_NEED,
    edition: str = "{}",
    area: str = COUNCIL,
    included_in: tuple[tuple[str, str], ...] = (),
) -> Measure:
    """Describe a count from a loader's table of councils as a need.

    The table can be of a bigger kind of area, such as counties, whose figures
    are shared out to the councils in them: see :attr:`Measure.area`.

    The loader is called only when the figures are fetched, and holds what it
    fetched until :func:`clear_need_cache` is called, so measures read from
    one table share one download. A council the table gives no count for is
    listed as missing, never counted as none.

    Args:
        measure_id: The name the need option takes.
        label: What is counted, in a few words.
        source: The published source to cite.
        load: The loader, which returns a table with one row per council and
            ``geography_code`` and ``geography_name`` columns.
        column: The column of the loader's table that holds the count.
        period: The column that holds the period the figures are for.
        origin: Who the figures are fetched from, such as "MHCLG".
        nations: The nations the figures cover, as letters.
        reason: Why the measure is a fair one to use.
        caveat: What to bear in mind about the figures.
        advice: What to check when the figures cannot be loaded.
        words: The words a result uses for what is counted.
        edition: How a result cites the period, as for :class:`Measure`.
        area: The kind of area the table is of, as for :class:`Measure`.
        included_in: Areas the table counts in another's figures, as for
            :class:`Measure`.
    """
    return Measure(
        id=measure_id,
        label=label,
        source=replace(source, used_for=f"{LABELS['need']}: {label}."),
        fetch=lambda: _council_figures(load(), column, period),
        origin=origin,
        nations=nations,
        reason=reason,
        caveat=caveat,
        advice=advice,
        words=words,
        edition=edition,
        area=area,
        included_in=included_in,
    )


# Census 2021 table TS008, sex. Sex 0 is everyone.
RESIDENTS = nomis_measure(
    measure_id="residents",
    label="Residents of every age",
    dataset=CENSUS_SEX,
    filters={"c_sex": 0},
    reason=_CENSUS_REASON,
    caveat=(
        "The residents are everyone counted on census day, 21 March 2021, "
        "of every age. Not all of them need what you offer."
    ),
    words=ALL_RESIDENTS,
)
_AGAINST_HOUSEHOLDS = (
    "Setting the people you help, or what you provide, against households "
    "shows where you do more or less between places, not a share of them."
)
_HOUSEHOLDS_NOT_PEOPLE = (
    f"{_AGAINST_HOUSEHOLDS} Councils that sent no figures for the quarter are left out."
)
_MHCLG_ADVICE = (
    "MHCLG's tables may have moved or changed. They are listed at "
    f"{homelessness.LIVE_TABLES_PAGE}."
)
_CHILDREN_NOT_PEOPLE = (
    "The figures count children under 16, not people of every age, in families "
    "whose income is below 60% of the UK's median that year. A family is "
    "counted only if it claimed Child Benefit and Universal Credit, tax "
    "credits or Housing Benefit during the year, so a family on low income "
    "that claimed none of these is missed. Setting the people you help, or "
    "what you provide, against these children shows where you do more or "
    "less between places, not a share of them."
)
_DWP_REASON = (
    "DWP counts the children in every council each year, from benefit and tax "
    "credit records."
)
_DWP_ADVICE = (
    "DWP's statistics may have moved or changed. They are listed at "
    f"{low_income.COLLECTION_PAGE}."
)
_NOT_VACCINATED = (
    "UKHSA publishes the figures for upper-tier councils: counties, and "
    "councils that are their own upper tier. A district takes its share of "
    "its county's figure, by its residents at the 2021 Census, so districts "
    "in one county differ only in their residents. UKHSA counts the City of "
    "London in Hackney's figures, the Isles of Scilly in Cornwall's and "
    "Rutland in Leicestershire's, so each of those is shared between both "
    "areas in the same way. UKHSA says the children recorded are uncertain "
    "where people move often, as in London, so coverage there may be "
    "underestimated, and children not vaccinated overcounted. Setting the "
    "people you help, or what you provide, against these children shows "
    "where you do more or less between places, not a share of them."
)


def _not_vaccinated(
    measure_id: str,
    label: str,
    vaccine: str,
    age: str,
    without: str,
    words: NeedWords,
) -> Measure:
    """Describe the children not vaccinated with one vaccine at one age as a need.

    UKHSA publishes the figures for upper-tier councils, so they are shared out
    to councils.

    Args:
        measure_id: The name the need option takes.
        label: What is counted, in a few words.
        vaccine: The vaccine, as UKHSA names it, such as "MMR1".
        age: The age the children reached, as UKHSA gives it, such as "24
            months".
        without: Which children are counted, such as "who turned 2 during the
            year without a first dose".
        words: The words a result uses for the children counted.
    """

    def load() -> Any:
        table = nw.from_native(vaccinations.load_vaccinations(), eager_only=True)
        chosen = table.filter(nw.col("vaccine") == vaccine, nw.col("age") == age)
        if chosen.is_empty():
            msg = f"UKHSA's tables have no {vaccine} at {age}."
            raise ValueError(msg)
        return chosen.to_native()

    return council_measure(
        measure_id=measure_id,
        label=label,
        source=UKHSA_CHILDHOOD_VACCINATIONS,
        load=load,
        column="not_vaccinated",
        period="year",
        origin="UKHSA",
        nations=("E",),
        reason=(
            "UKHSA counts every child in England who reaches the age during the "
            "year, from child health records."
        ),
        caveat=(
            f"The figures count children, not people of every age: those {without} "
            f"of the measles, mumps and rubella (MMR) vaccine. {_NOT_VACCINATED}"
        ),
        advice=(
            "UKHSA's statistics may have moved or changed. They are listed at "
            f"{vaccinations.COLLECTION_PAGE}."
        ),
        words=words,
        area="county",
        included_in=vaccinations.INCLUDED_IN,
    )


_OFFENCES = (
    "The figures count offences the police recorded in one year, not people "
    "or victims: one person can be the victim of many offences, and many "
    "offences have no one victim. An offence is counted where it was "
    "recorded, not where its victim lives, and forces record crime in "
    "different ways. Fraud is not included. Offences the police could not "
    "place in a partnership, which ONS lists as 'Unassigned', are left out, "
    "so some forces' partnerships are undercounted, and a partnership whose "
    "figures ONS marks as incomplete is left out and named. ONS publishes "
    "the figures for community safety partnerships, most of them one council; "
    "a partnership of several councils is shared out among them by their "
    "residents at the 2021 Census. Setting the people you help, or what you "
    "provide, against offences shows where you do more or less between "
    "places, not a share of anyone."
)


def _offences(measure_id: str, label: str, column: str) -> Measure:
    """Describe the offences of one kind the police recorded as a need.

    ONS publishes them for community safety partnerships, so they are shared
    out to councils.

    Args:
        measure_id: The name the need option takes.
        label: What is counted, in a few words.
        column: The column of :func:`uk_open_data.crime.load_crime` it reads.
    """
    return council_measure(
        measure_id=measure_id,
        label=label,
        source=ONS_POLICE_RECORDED_CRIME,
        load=crime.load_crime,
        column=column,
        period="year",
        origin="ONS",
        nations=("E", "W"),
        reason=(
            "Police forces record the crimes reported to them by the Home "
            "Office Counting Rules, and ONS publishes the count for every "
            "community safety partnership each quarter."
        ),
        caveat=_OFFENCES,
        advice=(
            "ONS's tables may have moved or changed. They are listed at "
            f"{crime.DATASET_PAGE}."
        ),
        words=OFFENCES_RECORDED,
        area="community_safety_partnership",
    )


_SEEKING_ASYLUM = (
    "The figures count people seeking asylum, adults and children, who were "
    "on Home Office support on the last day of one quarter: in its "
    "accommodation, in a hotel, or living with friends or family on money to "
    "live on. The Home Office decides where most of them live, so the figures "
    "show where it houses people, and they change as it opens and closes "
    "accommodation, hotels above all. Some of them have had a decision and are "
    "still on its support, such as people refused asylum who cannot yet leave "
    "the UK, whom it supports under Section 4. People seeking asylum who are "
    "not on its support are not counted, nor are children seeking asylum on "
    "their own, whom councils support. "
    "A council the Home Office does not list had no one on its support that "
    "day, and counts as none. "
    "Setting the people you help, or what you provide, against them shows "
    "where you do more or less between places, not a share of them."
)


def _supported_by_council() -> Any:
    """Each council's people seeking asylum on Home Office support, latest date.

    The Home Office counts them by type of support and of accommodation, so
    each council's rows are added up, by its code. A council with any count
    held back is missing, so it is never part-counted. The Home Office lists
    only the councils with someone on its support, so one it leaves out, by
    any year's code, has none.
    """
    table = nw.from_native(asylum.load_asylum_support(asylum.LATEST), eager_only=True)
    totals = (
        table.filter(~nw.col("geography_code").is_null())
        .group_by("geography_code")
        .agg(
            nw.col("geography_name").first(),
            nw.col("people").sum(),
            nw.col("people").count().alias("counted"),
            nw.len().alias("listed"),
        )
        .rows(named=True)
    )
    as_at = table["date"][0]
    figures = [
        {
            "geography_code": row["geography_code"],
            "geography_name": row["geography_name"],
            "date": as_at,
            "people": row["people"] if row["counted"] == row["listed"] else None,
        }
        for row in totals
    ]
    reached = {current_code(row["geography_code"]) for row in totals}
    none = [
        {"geography_code": code, "geography_name": name, "date": as_at, "people": 0.0}
        for code, name in local_authorities().items()
        if code not in reached
    ]
    return dicts_to_frame([*figures, *none])


_WELSH_DUTIES = (
    "Wales's duties come from the Housing (Wales) Act 2014 and England's from "
    "the Homelessness Reduction Act 2017, so the two nations count differently, "
    "and these figures cover Wales alone. StatsWales rounds each count to the "
    "nearest 3 and holds back any below 3, so such a council is left out."
)


def _welsh_duty(measure_id: str, label: str, column: str, counted: str) -> Measure:
    """Describe the households Welsh councils helped under one duty as a need.

    Args:
        measure_id: The name the need option takes.
        label: What is counted, in a few words.
        column: The column of
            :func:`uk_open_data.homelessness.load_homelessness_wales` it reads.
        counted: Which households are counted, as the caveat's first sentence.
    """
    return council_measure(
        measure_id=measure_id,
        label=label,
        source=WELSH_GOVERNMENT_HOMELESSNESS,
        load=lambda: homelessness_wales.load_homelessness_wales(
            homelessness_wales.LATEST
        ),
        column=column,
        period="year",
        origin="Welsh Government",
        nations=("W",),
        reason=(
            "Councils in Wales report the households they help under each "
            "duty to the Welsh Government every year."
        ),
        caveat=f"{counted} {_WELSH_DUTIES} {_AGAINST_HOUSEHOLDS}",
        advice=(
            "StatsWales's table may have moved or changed. It is at "
            f"{homelessness_wales.DATASET_PAGE}."
        ),
    )


MEASURES = {
    measure.id: measure
    for measure in (
        _unemployed("unemployed", "Unemployed people aged 16 to 64", (1, 2)),
        _unemployed("unemployed_women", "Unemployed women aged 16 to 64", (1,)),
        _unemployed("unemployed_men", "Unemployed men aged 16 to 64", (2,)),
        RESIDENTS,
        # Census 2021 table TS011, households by deprivation dimensions.
        # Categories 4 and 5 are households deprived in three and in four of
        # the four dimensions.
        nomis_measure(
            measure_id="households_deprived_in_three_or_more_dimensions",
            label=(
                "Households deprived in three or more of the census's four dimensions"
            ),
            dataset=CENSUS_DEPRIVATION,
            filters={"c2021_dep_6": [4, 5]},
            reason=_CENSUS_REASON,
            caveat=(
                "The figures count households, not people, on census day, 21 "
                "March 2021: those deprived in three or four of the census's "
                "dimensions of education, employment, health and disability, "
                "and housing, as ONS defines them. These are not the Index of "
                "Multiple Deprivation's domains. The employment dimension "
                "counts unemployment, which the pandemic affected then. "
                f"{_AGAINST_HOUSEHOLDS}"
            ),
            words=HOUSEHOLDS_IN_NEED,
        ),
        # Census 2021 table RM028, ethnic group by occupancy rating for
        # bedrooms, counts the people in each household. Ethnic group 0 is
        # everyone, and rating 4 is -1 or less: one bedroom or more too few.
        nomis_measure(
            measure_id="people_in_overcrowded_households",
            label=(
                "People in overcrowded households, with fewer bedrooms than they need"
            ),
            dataset=CENSUS_OCCUPANCY,
            filters={"c2021_eth_8": 0, "c2021_occrat_bedrooms_5": 4},
            reason=_CENSUS_REASON,
            caveat=(
                "The figures count people on census day, 21 March 2021, in "
                "households with fewer bedrooms than they need for the ages, "
                "sexes and relationships of the people in them, by the bedroom "
                "standard. People living in communal establishments, such as "
                "care homes, are not counted."
            ),
        ),
        council_measure(
            measure_id="owed_a_homelessness_duty",
            label="Households owed a homelessness prevention or relief duty",
            source=MHCLG_HOMELESSNESS,
            load=homelessness.load_homelessness,
            column="households_owed_a_duty",
            period="quarter",
            origin="MHCLG",
            nations=("E",),
            reason="Councils report the households they assess to MHCLG each quarter.",
            caveat=(
                "The figures count households, not people: those a council "
                "assessed as owed a prevention or relief duty in one quarter. A "
                "household that asked for help in an earlier quarter is not "
                f"counted again. {_HOUSEHOLDS_NOT_PEOPLE}"
            ),
            advice=_MHCLG_ADVICE,
        ),
        council_measure(
            measure_id="in_temporary_accommodation",
            label="Households in temporary accommodation",
            source=MHCLG_HOMELESSNESS,
            load=homelessness.load_homelessness,
            column="households_in_temporary_accommodation",
            period="quarter",
            origin="MHCLG",
            nations=("E",),
            reason="Councils report the households they place to MHCLG each quarter.",
            caveat=(
                "The figures count households, not people, in temporary "
                "accommodation on the last day of one quarter. A household "
                "placed in another council's area is counted by the council "
                f"that placed it. {_HOUSEHOLDS_NOT_PEOPLE}"
            ),
            advice=_MHCLG_ADVICE,
        ),
        council_measure(
            measure_id="households_in_fuel_poverty",
            label="Households in fuel poverty",
            source=DESNZ_FUEL_POVERTY,
            load=fuel_poverty.load_fuel_poverty,
            column="households_in_fuel_poverty",
            period="year",
            origin="DESNZ",
            nations=("E",),
            reason="DESNZ estimates fuel poverty for every council in England.",
            caveat=(
                "The figures count households, not people: those in fuel poverty "
                "in one year, by the Low Income Low Energy Efficiency measure. "
                "They are modelled estimates, published as Official Statistics "
                "in Development: DESNZ says to use them for general patterns, "
                "and to find places of particularly high or low fuel poverty. "
                f"{_AGAINST_HOUSEHOLDS}"
            ),
            advice=(
                "DESNZ's tables may have moved or changed. The edition read is "
                f"at {fuel_poverty.RELEASE_PAGE}."
            ),
            edition="{} data. Official Statistics in Development",
        ),
        # DWP's councils are those of April 2023, brought forward to today's
        # with every other need's.
        council_measure(
            measure_id="children_in_low_income_families",
            label="Children under 16 in low income families, before housing costs",
            source=DWP_CHILDREN_LOW_INCOME,
            load=low_income.load_low_income,
            column="children_before_housing_costs",
            period="year",
            origin="DWP",
            nations=("E", "W"),
            reason=_DWP_REASON,
            caveat=(
                f"{_CHILDREN_NOT_PEOPLE} Income is counted before housing "
                "costs, as in DWP's headline figures."
            ),
            advice=_DWP_ADVICE,
            words=CHILDREN_IN_LOW_INCOME_FAMILIES,
        ),
        council_measure(
            measure_id="children_in_low_income_families_after_housing_costs",
            label="Children under 16 in low income families, after housing costs",
            source=DWP_CHILDREN_LOW_INCOME,
            load=low_income.load_low_income,
            column="children_after_housing_costs",
            period="year",
            origin="DWP",
            nations=("E", "W"),
            reason=_DWP_REASON,
            caveat=(
                f"{_CHILDREN_NOT_PEOPLE} Income is counted after housing costs, "
                "so more children count where housing costs more."
            ),
            advice=_DWP_ADVICE,
            words=CHILDREN_IN_LOW_INCOME_FAMILIES,
        ),
        _not_vaccinated(
            "children_without_mmr1_by_2",
            "Children without a first dose of MMR vaccine by age 2",
            "MMR1",
            "24 months",
            "who turned 2 during the year without a first dose",
            CHILDREN_WITHOUT_MMR1,
        ),
        _not_vaccinated(
            "children_without_mmr2_by_5",
            "Children without a second dose of MMR vaccine by age 5",
            "MMR2",
            "5 years",
            "who turned 5 during the year without both doses",
            CHILDREN_WITHOUT_MMR2,
        ),
        _offences(
            "recorded_crime",
            "Crimes recorded by the police, excluding fraud",
            "total_recorded_crime",
        ),
        _offences(
            "violence_against_the_person",
            "Violence against the person recorded by the police",
            "violence_against_the_person",
        ),
        # The Home Office counts every nation's councils, with today's codes.
        # The analyses compare England and Wales.
        council_measure(
            measure_id="people_seeking_asylum_supported",
            label="People seeking asylum on Home Office support",
            source=HOME_OFFICE_ASYLUM_SUPPORT,
            load=_supported_by_council,
            column="people",
            period="date",
            origin="Home Office",
            nations=("E", "W"),
            reason=(
                "The Home Office counts everyone on its asylum support in each "
                "council at the end of every quarter, from its own records."
            ),
            caveat=_SEEKING_ASYLUM,
            advice=(
                "The Home Office's tables may have moved or changed. They are "
                f"listed at {asylum.DATA_TABLES_PAGE}."
            ),
            words=PEOPLE_SEEKING_ASYLUM,
            edition="As at {}",
        ),
        _welsh_duty(
            "helped_under_prevention_duty_wales",
            "Households in Wales helped under the homelessness prevention duty",
            "prevention_households",
            "The figures count households, not people: those threatened with "
            "homelessness whose prevention duty (section 66) ended in one "
            "financial year, whatever the outcome.",
        ),
        _welsh_duty(
            "helped_under_relief_duty_wales",
            "Households in Wales helped under the homelessness relief duty",
            "relief_households",
            "The figures count households, not people: homeless households "
            "whose relief duty (section 73) ended in one financial year, "
            "whatever the outcome. A household whose homelessness could not "
            "be prevented is counted here and under the prevention duty.",
        ),
    )
}


@dataclass(frozen=True)
class Authority:
    """One local authority and the people in need there."""

    code: str
    name: str
    need: float


def names_of(authorities: Mapping[str, Authority]) -> dict[str, str]:
    """The name of each local authority, by its code."""
    return {code: area.name for code, area in authorities.items()}


@dataclass(frozen=True)
class Need:
    """The need figures a run compares places by.

    Attributes:
        authorities: Each local authority with a figure, by code.
        missing: Each local authority the figures list with no figure, such
            as a council that sent none for the quarter: its name by its code.
        gap: A sentence that names those, or empty when there are none.
    """

    authorities: dict[str, Authority]
    missing: dict[str, str]
    gap: str

    @cached_property
    def names(self) -> dict[str, str]:
        """The name of every local authority listed, with a figure or without."""
        return names_of(self.authorities) | self.missing

    @cached_property
    def _codes(self) -> dict[str, str]:
        """Each code and name, as the shared matcher keys it, with its code."""
        return places_by_key(self.names)

    def code_for(self, place: Any) -> str | None:
        """The code of the local authority a name or code given stands for.

        A local authority listed with no figure has one too, so a place given
        for it is not taken for a misspelt one. A council's code or name from
        any year stands for today's.

        Returns:
            The code, or None when no local authority listed has that name or
            code.
        """
        return self._codes.get(place_key(place))


@dataclass(frozen=True)
class Compared:
    """The local authorities the charity's reach is compared across."""

    codes: tuple[str, ...]
    label: str
    reason: str
    named: bool
    # True when the area was worked out from where the people live.
    guessed: bool = False


# --- options ---------------------------------------------------------------


def read_top(options: dict[str, Any]) -> int:
    """Read and check how many places to list."""
    value = options.get("top")
    if isinstance(value, bool) or not isinstance(value, int):
        msg = f"{said('top')} must be a whole number."
        raise AnalysisInputError(msg, option="top")
    if not 1 <= value <= MAX_TOP:
        msg = f"{said('top')} must be from 1 to {MAX_TOP}."
        raise AnalysisInputError(msg, option="top")
    return value


def read_measure(wanted: Any) -> Measure:
    """Turn the need option into a measure."""
    if isinstance(wanted, str) and wanted in MEASURES:
        return MEASURES[wanted]
    if isinstance(wanted, Mapping):
        return _custom_measure(wanted)
    msg = (
        f"{said('need')} must be one of: {', '.join(MEASURES)}. Or give a "
        "Nomis table as {'dataset': ..., 'label': ..., 'filters': {...}}."
    )
    raise AnalysisInputError(msg, option="need")


def _custom_measure(wanted: Mapping[str, Any]) -> Measure:
    """Check a need measure that names a Nomis table."""
    dataset = wanted.get("dataset")
    label = wanted.get("label")
    filters = wanted.get("filters", {})
    unknown = sorted(set(wanted) - {"dataset", "label", "filters"})
    problems = []
    if not isinstance(dataset, str) or not dataset.strip():
        problems.append(f"{said('need')} must give a Nomis 'dataset' id.")
    if not isinstance(label, str) or not label.strip():
        problems.append(
            f"{said('need')} must give a 'label' that says what is counted."
        )
    if not isinstance(filters, Mapping) or any(
        not isinstance(name, str) or name.lower() in RESERVED_FILTERS
        for name in filters
    ):
        problems.append(
            f"The 'filters' of {said('need')} must be category names and "
            f"codes, and cannot set {', '.join(RESERVED_FILTERS)}."
        )
    if unknown:
        # The names are not repeated: they came from the person.
        entries = "an entry" if len(unknown) == 1 else f"{len(unknown)} entries"
        problems.append(
            f"{said('need')} has {entries} it does not take. It takes only "
            "'dataset', 'label' and 'filters'."
        )
    if problems:
        raise AnalysisInputError(problems, option="need")
    return nomis_measure(
        measure_id="custom",
        label=str(label).strip(),
        dataset=str(dataset).strip(),
        filters=dict(filters),
        reason="You chose this table.",
        caveat=(
            "The need figures are the latest that Nomis holds for the table "
            "you chose. Check that their date suits your data."
        ),
        advice=(
            f"Check that {said('need')} names a table Nomis publishes by local "
            "authority, and that its filters are category names and codes."
        ),
    )


def not_listed_rows(positions: list[int]) -> str:
    """Say which rows name a local authority that the need figures do not list."""
    return (
        f"{plural(len(positions), 'row')} named a local authority that the "
        f"need figures do not list: {where_rows(positions)}. "
        f"{HOW_TO_NAME_A_PLACE}"
    )


# --- need figures ----------------------------------------------------------


def load_need(measure: Measure, trail: Trail) -> Need:
    """Load people in need by local authority, in the nations the measure covers.

    A copy kept on this machine is used when there is one. Otherwise the
    figures are fetched from where the measure says. A local authority the
    figures list with no figure is named in a warning.
    """
    kept = _read_kept(measure.id) if measure.id in MEASURES else None
    figures, source, where = _kept_or_fetched(measure, measure.source, kept)
    figures, moved = _in_todays_codes(figures)
    shared = None
    if measure.area != COUNCIL:
        figures, shared = _shared_to_councils(figures, measure)
    rows = figures.rows
    if not rows:
        msg = (
            "The need figures list no local authority in "
            f"{measure.covers_either}. Check {said('need')}."
        )
        raise AnalysisInputError(msg, option="need")
    trail.sources.append(source)
    trail.working.append(
        Step(
            title="Loaded the need figures",
            detail=(
                f"{measure.label}: {round(sum(need for _, _, need in rows)):,} "
                f"{measure.words.noun} in {len(rows)} local authorities in "
                f"{measure.covers}. From {source.name}. {where}"
            ),
        )
    )
    note_moved_codes(trail, moved, "need figures")
    if shared is not None:
        _note_shared(trail, measure, shared)
    no_figure = shared.no_figure if shared is not None else ()
    gap = _no_figures(measure, figures, no_figure) if figures.missing else ""
    if gap:
        trail.warnings.append(gap)
    return Need(
        authorities={
            code: Authority(code=code, name=name, need=need)
            for code, name, need in rows
        },
        missing=dict(figures.missing),
        gap=gap,
    )


@dataclass(frozen=True)
class _Shared:
    """How figures for bigger areas were shared out to councils.

    Attributes:
        areas: How many areas had a figure.
        published: How many councils are made of whole areas, so took the
            figures as published.
        estimated: How many councils took a share of an area's figure.
        no_figure: The names of areas that hold a council but have no figure.
        unplaced: The names of areas the figures list that hold no council.
        included: Each area the figures counted in another's, as "City of
            London in Hackney".
    """

    areas: int
    published: int
    estimated: int
    no_figure: tuple[str, ...]
    unplaced: tuple[str, ...]
    included: tuple[str, ...]


def _shared_to_councils(figures: Figures, measure: Measure) -> tuple[Figures, _Shared]:
    """Share figures for bigger areas out to the councils in them, by residents.

    Each council takes the figure of each area it lies in, times its share of
    that area's residents at the 2021 Census, rounded to a whole number of
    what the need counts, such as people or offences. An area the
    source counts in another's figures (:attr:`Measure.included_in`), with no
    figure of its own, shares that figure as if the two were one area. A
    council made of whole areas takes their figures as published. A council
    with any part in an area with no figure is missing whole, so it is never
    part-counted.

    Returns:
        The figures by council, and how they were shared.
    """
    counts = {code: count for code, _, count in figures.rows}
    lookup = [
        part
        for part in local_authority_lookup(measure.area)
        if part.lad_code[:1] in measure.nations
    ]
    area_names = {part.area_code: part.area_name for part in lookup}
    # Only into an area the lookup has, so an area is never given the whole
    # of a figure it shares with one that cannot be placed.
    into = {
        area: whole
        for area, whole in measure.included_in
        if area not in counts and whole in area_names
    }
    parts: dict[str, list[CouncilPart]] = defaultdict(list)
    for part in _merged(lookup, into):
        parts[part.lad_code].append(part)
    rows: list[tuple[str, str, float]] = []
    missing: list[tuple[str, str]] = []
    no_figure: dict[str, str] = {}
    published = 0
    for code, council in parts.items():
        name = council[0].lad_name
        lacking = {
            p.area_code: p.area_name for p in council if p.area_code not in counts
        }
        if lacking:
            missing.append((code, name))
            no_figure |= lacking
            continue
        share = sum(counts[part.area_code] * part.share_of_area for part in council)
        rows.append((code, name, float(round(share))))
        published += all(part.share_of_area == 1 for part in council)
    listed = figures.names
    shared = _Shared(
        areas=len(counts.keys() & area_names.keys()),
        published=published,
        estimated=len(rows) - published,
        no_figure=tuple(sorted(no_figure.values())),
        unplaced=tuple(
            sorted(name for code, name in listed.items() if code not in area_names)
        ),
        included=tuple(
            f"{area_names[area]} in {area_names[whole]}"
            for area, whole in into.items()
            if area in area_names and whole in counts
        ),
    )
    return replace(figures, rows=tuple(rows), missing=tuple(missing)), shared


def _merged(parts: list[CouncilPart], into: Mapping[str, str]) -> list[CouncilPart]:
    """Join each area counted in another's figures to that other, by residents.

    Args:
        parts: The parts of councils in areas.
        into: Each area to join, with the area it joins.

    Returns:
        The parts, with those of joined areas under the code and name of the
        area they join, and their share of the two areas' residents together.
    """
    joined = set(into.values())
    area_names = {part.area_code: part.area_name for part in parts}
    residents: Counter[str] = Counter()
    for part in parts:
        residents[into.get(part.area_code, part.area_code)] += part.residents
    merged = []
    for part in parts:
        area = into.get(part.area_code, part.area_code)
        merged.append(
            replace(
                part,
                area_code=area,
                area_name=area_names.get(area, part.area_name),
                share_of_area=part.residents / residents[area],
            )
            if area in joined
            else part
        )
    return merged


def _note_shared(trail: Trail, measure: Measure, shared: _Shared) -> None:
    """Say how figures for bigger areas were shared out, and cite the lookup."""
    one = _area_word(measure.area)
    trail.cite(
        ONS_LOCAL_AUTHORITY_LOOKUPS,
        f"Sharing need figures for {one}s out to councils, by residents.",
    )
    published = (
        f" The figures of {plural(shared.published, 'council')} are as "
        f"published, because each is made of whole {one}s."
        if shared.published
        else ""
    )
    estimated = (
        f" The figures of {plural(shared.estimated, 'council')} are estimates."
        if shared.estimated
        else ""
    )
    included = (
        f" {measure.origin}'s figures count {names(shared.included)}, so each "
        "pair was shared out as one area."
        if shared.included
        else ""
    )
    trail.working.append(
        Step(
            title="Shared the figures out to councils",
            detail=(
                f"The need figures are for {plural(shared.areas, one)}. Each "
                f"council took its share of the figure for each {one} it lies "
                f"in, by its share of that {one}'s residents at the 2021 "
                f"Census, in whole {measure.words.unit}."
                f"{included}{published}{estimated}"
            ),
        )
    )
    if shared.unplaced:
        trail.warnings.append(
            f"These areas in {measure.origin}'s figures are not among today's "
            f"{one}s, so they are left out of the comparison: "
            f"{'; '.join(shared.unplaced)}."
        )


def _area_word(area: str) -> str:
    """How a result names one area of a bigger kind, such as "police force area"."""
    return AREA_WORDS.get(area, area.replace("_", " "))


def _no_figures(
    measure: Measure, figures: Figures, no_figure: tuple[str, ...] = ()
) -> str:
    """Name the local authorities the need figures have no figure for.

    For figures shared out from bigger areas, also name the areas with no
    figure, given in ``no_figure``, so a person knows which to look for.
    """
    period = f" for {figures.edition}" if figures.edition else ""
    named = "; ".join(sorted(name for _, name in figures.missing))
    if no_figure:
        areas = plural(len(no_figure), _area_word(measure.area))
        return (
            f"{measure.origin} has no figures{period} for {areas}: "
            f"{'; '.join(no_figure)}. So these local authorities are left "
            f"out of the comparison: {named}."
        )
    count = len(figures.missing)
    places = "1 local authority" if count == 1 else f"{count} local authorities"
    return (
        f"{measure.origin} has no figures{period} from {places}: {named}. They "
        "are left out of the comparison."
    )


def load_residents(trail: Trail, fetch: bool) -> dict[str, float] | None:
    """Load residents by local authority, to turn a count of need into a rate.

    A copy kept on this machine is used when there is one. Otherwise the
    residents are fetched from Nomis when ``fetch`` is true. When it is not,
    None is returned, so a run that was kept off the network stays off it.

    Returns:
        Residents by local authority code, or None when there are none to use.
    """
    kept = _read_kept(RESIDENTS.id)
    if kept is None and not fetch:
        return None
    source = replace(
        RESIDENTS.source, used_for="Residents, to set people in need against."
    )
    figures, source, where = _kept_or_fetched(RESIDENTS, source, kept)
    figures, moved = _in_todays_codes(figures)
    rows = figures.rows
    trail.sources.append(source)
    trail.working.append(
        Step(
            title="Loaded the residents",
            detail=(
                f"{round(sum(people for _, _, people in rows)):,} residents in "
                f"{len(rows)} local authorities, to turn people in need into a "
                f"rate for the map. From {source.name}. {where}"
            ),
        )
    )
    note_moved_codes(trail, moved, "residents")
    return {code: people for code, _, people in rows}


def _in_todays_codes(figures: Figures) -> tuple[Figures, int]:
    """Move figures given by older council codes to today's.

    The figures of councils that merged are added up. A council with any
    older part missing a figure is missing whole, so it is never part-counted.
    Where the figures also list a council under today's code, that figure is
    the one used, so nothing is counted twice.

    Returns:
        The figures under today's codes, and how many older codes they gave.
    """
    listed = figures.names
    moved = sum(1 for code in listed if retired(code))
    if not moved:
        return figures, 0
    plan = todays_codes(listed)
    names = local_authorities()
    named = {
        today: listed.get(today) or names.get(today, listed[code])
        for code, today in plan.items()
    }
    missing = {plan[code] for code, _ in figures.missing if code in plan}
    totals = bring_forward(
        {code: count for code, _, count in figures.rows if code in plan}
    )
    rows = tuple(
        (code, named[code], count)
        for code, count in totals.items()
        if code not in missing
    )
    return replace(
        figures, rows=rows, missing=tuple((code, named[code]) for code in missing)
    ), moved


def _kept_or_fetched(
    measure: Measure, source: Source, kept: tuple[Figures, str] | None
) -> tuple[Figures, Source, str]:
    """Take the figures from a kept copy, or fetch them.

    Only local authorities in the nations the measure covers are kept.

    Returns:
        The figures, the source as it should be cited, with the period the
        figures are for, and a sentence that says where they came from.
    """
    if kept is not None:
        figures, note = kept
        cited = kept_copy(_with_edition(source, figures, measure), note)
        return _in_nations(figures, measure), cited, KEPT_COPY_USED
    try:
        figures = _in_nations(measure.fetch(), measure)
    except (TypeError, ValueError, KeyError, requests.HTTPError) as error:
        # A failed answer is let out, as for every source, and the message
        # says whether asking again could help. Only a table the person named,
        # one that is not built in, is theirs to change, and only when it is
        # not there or Nomis does not take its filters. Nomis turning away
        # whoever asks is no fault of the table.
        built_in = measure.id in MEASURES
        if isinstance(error, requests.HTTPError) and (
            built_in or _http.status(error) not in TABLE_REFUSED
        ):
            raise
        # The error's own text can name the table a person gave, so it is
        # left out and the message says what to check instead.
        msg = f"The need figures could not be loaded from {measure.origin}."
        if measure.advice:
            msg = f"{msg} {measure.advice}"
        raise AnalysisInputError(msg, option=None if built_in else "need") from error
    cited = _with_edition(source, figures, measure)
    return figures, cited, f"Fetched from {measure.origin}."


def _with_edition(source: Source, figures: Figures, measure: Measure) -> Source:
    """Cite the period the figures are for, when they name one, as the measure says."""
    if not figures.edition:
        return source
    return replace(source, edition=measure.edition.format(figures.edition))


def _in_nations(figures: Figures, measure: Measure) -> Figures:
    """Keep the local authorities in the nations a measure covers."""

    def inside(code: str) -> bool:
        return code[:1] in measure.nations

    return replace(
        figures,
        rows=tuple(row for row in figures.rows if inside(row[0])),
        missing=tuple(place for place in figures.missing if inside(place[0])),
    )


def need_per_1000(
    codes: Sequence[str],
    authorities: dict[str, Authority],
    residents: dict[str, float] | None,
) -> list[float] | None:
    """People in need for each 1,000 residents, in the order of ``codes``.

    Returns:
        None when residents are not known for every place, so a map is never
        shaded by a mix of rates and counts.
    """
    if residents is None or any(not residents.get(code) for code in codes):
        return None
    return [round(1000 * authorities[code].need / residents[code], 1) for code in codes]


def _read_kept(need: str) -> tuple[Figures, str] | None:
    """Read the need figures kept on this machine, with the note that goes with them.

    A file kept before figures named their period or their missing places
    has neither.

    Returns:
        The figures and a note that says where they came from, or None when no
        copy is kept.
    """
    try:
        kept = read_kept(NEED_FOLDER, need, NEED_FILE_FORMAT)
        if kept is None:
            return None
        rows = tuple(
            (str(code), str(name), float(people))
            for code, name, people in kept["figures"]
        )
        missing = tuple(
            (str(code), str(name)) for code, name in kept.get("missing", [])
        )
        return Figures(rows, str(kept.get("edition", "")), missing), kept["note"]
    except (KeyError, TypeError, ValueError) as error:
        msg = (
            "The need figures kept on this machine could not be read. Fetch "
            "them again with uk_open_data.analyses.need_reach.download_need_figures()."
        )
        raise AnalysisInputError(msg) from error


def _council_figures(loaded: Any, column: str, period: str) -> Figures:
    """Read one count for each council, setting apart councils with none.

    Args:
        loaded: A loader's table, with one row per council.
        column: The column that holds the count.
        period: The column that holds the period the figures are for.
    """
    councils = nw.from_native(loaded, eager_only=True)
    named = ("geography_code", "geography_name", column)
    rows: list[tuple[str, str, float]] = []
    missing: list[tuple[str, str]] = []
    for given, name, count in zip(*(councils[n].to_list() for n in named), strict=True):
        code = str(given)
        if is_blank(count):
            missing.append((code, str(name)))
        else:
            rows.append((code, str(name), float(count)))
    periods = councils[period].to_list()
    return Figures(tuple(rows), str(periods[0]) if periods else "", tuple(missing))


@lru_cache(maxsize=32)
def _fetch_need(dataset: str, filters: str) -> tuple[tuple[str, str, float], ...]:
    """Fetch one need measure from Nomis, once per process.

    Args:
        dataset: The Nomis dataset id.
        filters: The category filters, as JSON text so they can be a cache key.

    Returns:
        Local authority code, name and people in need, for every local
        authority Nomis lists.

    Raises:
        ValueError: If Nomis has no such table, or it has no count by local
            authority.
    """
    # Nomis gives every measure of a table unless one is named, and some
    # tables hold a percentage beside each count. The analysis adds the rows up,
    # so it asks for counts alone, unless the filters name another measure.
    query: dict[str, Any] = {
        "time": "latest",
        "measures": COUNT_MEASURE,
        **json.loads(filters),
    }
    loaded = load_ons(
        dataset,
        geography_type="LAD",
        select=["geography_code", "geography_name", "obs_value"],
        **query,
    )
    frame = nw.from_native(loaded, eager_only=True)
    wanted = ("geography_code", "geography_name", "obs_value")
    if any(name not in frame.columns for name in wanted):
        msg = "The table has no count for each local authority."
        raise ValueError(msg)
    totals: dict[str, float] = {}
    names: dict[str, str] = {}
    columns = [frame[name].to_list() for name in wanted]
    for code, name, value in zip(*columns, strict=True):
        key = str(code)
        if is_blank(value):
            continue
        totals[key] = totals.get(key, 0.0) + float(value)
        names[key] = str(name)
    return tuple((code, names[code], need) for code, need in totals.items())


def need_figures_path(need: str = "unemployed") -> Path | None:
    """Return where a need's figures are kept on this machine, or None.

    Args:
        need: One of the needs the analysis has built in, such as ``unemployed``.
    """
    path = kept_file(NEED_FOLDER, need)
    return path if need in MEASURES and path.is_file() else None


def keep_need_figures(
    need: str,
    figures: Iterable[tuple[str, str, float]],
    note: str,
    *,
    edition: str = "",
    missing: Iterable[tuple[str, str]] = (),
) -> Path:
    """Keep a need's figures on this machine, so the analysis does not fetch them.

    The analysis reads the copy instead of asking Nomis, MHCLG, DESNZ, DWP,
    UKHSA or ONS, so a server or a demonstration works without the network. The copy
    lives in the data folder (see :func:`uk_open_data.postcodes.offline.data_dir`).

    Args:
        need: One of the needs the analysis has built in, such as ``unemployed``.
        figures: Local authority code, name and count of need, one per local
            authority. For a need whose figures are for a bigger kind of area,
            such as counties, the code, name and count of each such area.
        note: Where the figures came from, in a few words. It is shown with
            the source in every result that uses the copy.
        edition: The period the figures are for, such as "April to June
            2026", when the source publishes more than one.
        missing: The code and name of each local authority, or bigger area,
            the source lists with no figure. A result that uses the copy names
            them.

    Returns:
        The path of the file written.

    Raises:
        ValueError: If the need is not one the analysis has built in.
    """
    measure = _built_in(need)
    content = {
        "need": need,
        "label": measure.label,
        "source": measure.source.id,
        "figures": [[code, name, people] for code, name, people in figures],
    }
    if edition:
        content["edition"] = edition
    places = [[code, name] for code, name in missing]
    if places:
        content["missing"] = places
    return write_kept(NEED_FOLDER, need, NEED_FILE_FORMAT, note, content)


def download_need_figures(need: str = "unemployed") -> Path:
    """Fetch a need's figures and keep them on this machine.

    The figures come from where the need says: Nomis for the census needs,
    MHCLG for the homelessness ones, DESNZ for fuel poverty, DWP for the low
    income ones, UKHSA for the vaccination ones and ONS for the crime ones.
    Run this once when a server is built, and again when new figures are
    published. Only public figures are fetched.

    Args:
        need: One of the needs the analysis has built in, such as ``unemployed``.

    Returns:
        The path of the file written.

    Raises:
        ValueError: If the need is not one the analysis has built in, or its
            source does not return a count for each local authority.
    """
    _built_in(need)
    clear_need_cache()
    return keep_fetched_need_figures(need)


def keep_fetched_need_figures(need: str) -> Path:
    """Keep a need's figures, fetching them only if they are not held in memory.

    Needs from one source then share one fetch. Call :func:`clear_need_cache`
    first for fresh figures.

    Args:
        need: One of the needs the analysis has built in, such as ``unemployed``.

    Returns:
        The path of the file written.

    Raises:
        ValueError: If the need is not one the analysis has built in, or its
            source does not return a count for each local authority.
    """
    measure = _built_in(need)
    figures = _in_nations(measure.fetch(), measure)
    note = f"fetched from {measure.origin} on {date.today().isoformat()}."
    return keep_need_figures(
        need, figures.rows, note, edition=figures.edition, missing=figures.missing
    )


@_caches.register
def clear_need_cache() -> None:
    """Forget the need figures fetched earlier in this process.

    Need figures are fetched once for each need and then kept in memory, so a
    server answers later runs without the network. Call this to fetch them
    again.
    """
    _fetch_need.cache_clear()
    homelessness.clear_cache()
    fuel_poverty.clear_cache()
    low_income.clear_cache()
    vaccinations.clear_cache()
    crime.clear_cache()
    asylum.clear_cache()
    homelessness_wales.clear_cache()


def _built_in(need: str) -> Measure:
    """Return a built-in need by its name, or say which ones there are."""
    if need not in MEASURES:
        msg = f"No need called '{need}'. Known needs: {', '.join(MEASURES)}."
        raise ValueError(msg)
    return MEASURES[need]


# --- the area compared -----------------------------------------------------


def choose_compared(wanted: Any, need: Need, measure: Measure) -> Compared:
    """Work out which local authorities to compare, from the area given.

    With no area given, every local authority is compared, and the area is
    named by the nations the need figures cover.

    Raises:
        AnalysisInputError: If the area is not one the figures can compare,
            such as a council they have no figure for.
    """
    if wanted is None:
        everywhere = measure.covers
        return Compared(
            codes=tuple(sorted(need.authorities)),
            label=everywhere,
            reason=(
                f"No area was given, so every local authority in {everywhere} "
                "is compared."
            ),
            named=False,
        )
    names = names_of(need.authorities)
    try:
        codes, label = named_areas(wanted, names, "need figures", measure.nations)
    except AnalysisInputError:
        if not need.missing or not _known_with_no_figure(wanted, need, measure):
            raise
        msg = (
            f"{need.gap} Leave them out of {said('catchment')}, or choose another need."
        )
        raise AnalysisInputError(msg, option="catchment") from None
    return Compared(codes=codes, label=label, reason="You gave the area.", named=True)


def _known_with_no_figure(wanted: Any, need: Need, measure: Measure) -> bool:
    """Whether the area would be known if the places with no figure counted."""
    try:
        named_areas(wanted, need.names, "need figures", measure.nations)
    except AnalysisInputError:
        return False
    return True


def guess_compared(
    located: dict[str, int],
    authorities: dict[str, Authority],
    min_share: float,
    measure: Measure,
) -> Compared:
    """Take the area served to be the local authorities where most people live.

    A local authority joins the area when it holds at least ``min_share`` of
    the people located. When none does, every local authority is compared,
    and the area is named by the nations the need figures cover.
    """
    total = sum(located.values())
    chosen = [
        code
        for code, n in sorted(located.items(), key=lambda item: (-item[1], item[0]))
        if total and n / total >= min_share
    ]
    if not chosen:
        everywhere = measure.covers
        return Compared(
            codes=tuple(sorted(authorities)),
            label=everywhere,
            reason=(
                f"No local authority holds as much as {min_share:.0%} of the "
                f"people located, so every local authority in {everywhere} is "
                "compared."
            ),
            named=False,
        )
    return Compared(
        codes=tuple(sorted(chosen)),
        label=", ".join(authorities[code].name for code in chosen),
        reason=(
            f"Each of these local authorities holds at least {min_share:.0%} "
            "of the people located."
        ),
        named=False,
        guessed=True,
    )


def require_some_need(need: Sequence[float], label: str) -> None:
    """Stop when the need figures count nobody in the area compared.

    Every rate and share is set against the total, so with none there is no
    answer to give.

    Raises:
        AnalysisInputError: If the need in the area adds up to zero.
    """
    if sum(need) > 0:
        return
    msg = (
        f"The need figures count nobody in the area you serve ({label}). "
        f"Check {said('need')} and {said('catchment')}."
    )
    raise AnalysisInputError(msg, option="need")


def high_need_cut(need: list[float]) -> float:
    """Return the count at or above which a local authority is high need.

    High need is the top quarter of the places compared, and at least one
    place. With ``n`` places the cut is the count of the place ranked
    ``n / 4`` from the top, rounded up, so places that tie with it are high
    need too.
    """
    places = -(-len(need) // HIGH_NEED_ONE_IN)
    return sorted(need, reverse=True)[places - 1]


# Said in a map's note, because a key lists every group whatever the map has.
FEW_PLACES = (
    " With fewer places than groups, the lowest place is in the lowest group "
    "and the highest in the highest."
)
ONE_PLACE = " One place alone is in the middle group."


def few_places(places: int, parts: int) -> str:
    """The words a map's note needs when it has fewer places than groups.

    Nothing is said of a map with a place for every group, where the words
    would only puzzle a reader.
    """
    if places == 1:
        return ONE_PLACE
    return FEW_PLACES if 1 < places < parts else ""


def equal_parts(values: list[float], parts: int) -> dict[int, int]:
    """Split positions into equal parts by value, lowest first.

    With fewer values than parts, each value is a part of its own, spread
    from the lowest part to the highest. So the highest value is in the top
    part, and a key that runs from low to high is true of the map. One value
    alone goes in the middle part: there is nothing to set it against.

    Returns:
        Position in ``values`` to part number, from 0.
    """
    order = sorted(range(len(values)), key=lambda i: (values[i], i))
    if len(order) == 1:
        return {order[0]: parts // 2}
    if len(order) < parts:
        last = len(order) - 1
        return {i: round(rank * (parts - 1) / last) for rank, i in enumerate(order)}
    return {i: rank * parts // len(order) for rank, i in enumerate(order)}


def band_by_need(need: list[float]) -> list[str]:
    """Put each local authority in a fifth of the area by people in need.

    Places with the same need are in one band, so councils that share their
    county's figure are never told apart by their order.
    """
    return [NEED_BANDS[part] for part in tied_parts(need, len(NEED_BANDS))]


def tied_parts(values: list[float], parts: int) -> list[int]:
    """Each value's part, from 0, as :func:`equal_parts` splits them.

    Values that are the same are in one part, the lowest of theirs, so equal
    values are never told apart by their order.
    """
    part = equal_parts(values, parts)
    lowest: dict[float, int] = {}
    for i, value in enumerate(values):
        lowest.setdefault(value, part[i])
    return [lowest[value] for value in values]


def few_in_need_bands(places: int) -> str:
    """What the note of a map shaded by :func:`band_by_need` says of few places."""
    return few_places(places, len(NEED_BANDS))
