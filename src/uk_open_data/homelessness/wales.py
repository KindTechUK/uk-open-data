"""
Statutory homelessness in Wales, by local authority

Loads the Welsh Government's figures on the households that local authorities
in Wales helped under the Housing (Wales) Act 2014, for each council and
financial year: the households whose prevention duty (section 66), relief duty
(section 73) or main housing duty (section 75) ended in the year, and those
for whom it ended well.

    >>> from uk_open_data.homelessness import load_homelessness_wales
    >>> councils = load_homelessness_wales("latest")
    >>> councils[["geography_name", "relief_households"]]

The year must be named, as "latest", a financial year such as "2024-25", or
"all", so that code says which figures it reads: the latest changes every
year.

Wales's duties are not England's, which come from the Homelessness Reduction
Act 2017, so these figures are not set beside MHCLG's.

Published on StatsWales under the Open Government Licence v3.0:
https://stats.gov.wales/en-GB/e856209f-09d4-4e98-824c-19c101813f67
"""

import csv
import re
from functools import lru_cache
from io import StringIO
from typing import Any

import narwhals.stable.v2 as nw

from uk_open_data import _caches, _http
from uk_open_data._frames import dicts_to_frame, marked_number_or_none
from uk_open_data.areas import local_authorities
from uk_open_data.imd.api import STATSWALES_API

DATASET = "e856209f-09d4-4e98-824c-19c101813f67"
DATA_URL = f"{STATSWALES_API}/{DATASET}/data?lang=en-gb&format=csv"
DATASET_PAGE = f"https://stats.gov.wales/en-GB/{DATASET}"
# The columns of StatsWales's long table that the loader reads.
VALUE = "Data values"
MEASURE = "Data description"
PERIOD = "Period"
AREA = "Area"
OUTCOME = "Outcomes"
# The table gives each count as a number, a rate and a percentage.
NUMBER = "Number"
# Wales and its regions have rows of their own. Any other area is a council.
NOT_COUNCILS = {"Wales", "North Wales", "Mid and South West Wales", "South East Wales"}
# The outcomes the loader reads, by how each starts and the section of the Act
# it names, such as "(Section 73)", with the column each fills. The outcome for
# all households under a section starts "Eligible"; the one for those it ended
# well for starts with how, such as "Successfully relieved".
OUTCOMES = {
    ("Eligible", "66"): "prevention_households",
    ("Successful prevention", "66"): "prevention_successful",
    ("Eligible", "73"): "relief_households",
    ("Successfully relieved", "73"): "relief_successful",
    ("Eligible", "75"): "main_duty_households",
    ("Positively discharged", "75"): "main_duty_discharged",
}
COLUMNS = tuple(OUTCOMES.values())
LATEST = "latest"
ALL = "all"
_SECTION = re.compile(r"\(Section (\d+)\)")
_YEAR = re.compile(r"\d{4}-\d{2}")


def load_homelessness_wales(year: str) -> Any:
    """Load the households Welsh councils helped under each homelessness duty.

    The figures are fetched once and held in memory for the rest of the
    session: :func:`clear_cache` forgets them.

    Args:
        year: Which financial year's figures to read: "latest", a year as
            StatsWales writes it, such as "2024-25", or "all" for every year
            since 2015-16. There is no default, so code says which it reads.

    Returns:
        A pandas or polars DataFrame, whichever is installed, with one row per
        council in Wales and year: ``geography_code``, ``geography_name``,
        ``year``, then for each duty the households whose duty ended in the
        year and those it ended well for: ``prevention_households``,
        ``prevention_successful``, ``relief_households``,
        ``relief_successful``, ``main_duty_households`` and
        ``main_duty_discharged``. StatsWales rounds each count to the nearest
        3 and holds back any below 3, so such a count is missing (null), never
        zero.

    Raises:
        ValueError: If ``year`` names no year the table holds, or the table's
            layout has changed.
        requests.RequestException: If the table cannot be fetched.
    """
    wanted = _wanted(year)
    table = _every_year()
    if wanted != ALL:
        years = sorted(table["year"].unique().to_list())
        chosen = years[-1] if wanted == LATEST else _held(wanted, years)
        table = table.filter(nw.col("year") == chosen)
    # A copy, so a caller that changes its table does not change the next one.
    return table.clone().to_native()


@_caches.register
def clear_cache() -> None:
    """Forget the figures fetched earlier in this session, to fetch them again."""
    _every_year.cache_clear()


def _wanted(year: str) -> str:
    """Read the year asked for, before anything is fetched.

    Raises:
        ValueError: If it is not "latest", "all" or a year such as "2024-25".
    """
    said = "".join(year.split()).casefold()
    if said in (LATEST, ALL) or _YEAR.fullmatch(said):
        return said
    msg = (
        f"year must be '{LATEST}', '{ALL}', or a financial year such as "
        f"'2024-25', not '{year}'."
    )
    raise ValueError(msg)


def _held(year: str, years: list[str]) -> str:
    """Return ``year`` when the table holds it, or say which years it holds.

    Args:
        year: The year asked for.
        years: The years the table holds, earliest first.
    """
    if year in years:
        return year
    msg = (
        f"StatsWales's homelessness table has no year {year}. It runs from "
        f"{years[0]} to {years[-1]}."
    )
    raise ValueError(msg)


@lru_cache(maxsize=1)
def _every_year() -> nw.DataFrame:
    """Fetch every year's figures, once until the cache is cleared."""
    content = _http.get(DATA_URL).content
    return nw.from_native(_read_councils(content), eager_only=True)


def _read_councils(content: bytes) -> Any:
    """Read each council's count of households under each duty, by year.

    Rows for Wales and its regions, and rates and percentages, are left out.
    Councils are named, not coded, so each takes the code ONS gives its name.
    A short row, such as a note, has its missing fields read as blank.
    """
    reader = csv.DictReader(StringIO(content.decode("utf-8-sig")), restval="")
    missing = next(
        (
            name
            for name in (VALUE, MEASURE, PERIOD, AREA, OUTCOME)
            if name not in (reader.fieldnames or ())
        ),
        None,
    )
    if missing:
        raise ValueError(_changed(f"the table has no column '{missing}'"))
    codes = {
        name: code for code, name in local_authorities().items() if code.startswith("W")
    }
    councils: dict[tuple[str, str], dict[str, int | None]] = {}
    for row in reader:
        area, year, column = row[AREA].strip(), row[PERIOD], _column(row[OUTCOME])
        if row[MEASURE] != NUMBER or area in NOT_COUNCILS or column is None:
            continue
        if area not in codes:
            raise ValueError(_changed(f"'{area}' is not a council in Wales"))
        counts = councils.setdefault((area, year), {})
        if column in counts:
            raise ValueError(_changed(f"{area} has '{row[OUTCOME]}' twice in {year}"))
        counts[column] = _count(row[VALUE])
    if not councils:
        raise ValueError(_changed("the table lists no council's number of households"))
    return dicts_to_frame(
        [
            {"geography_code": codes[area], "geography_name": area, "year": year}
            | dict.fromkeys(COLUMNS)
            | counts
            for (area, year), counts in councils.items()
        ]
    )


def _column(outcome: str) -> str | None:
    """The loader's column for an outcome, or None for one it does not read."""
    section = _SECTION.search(outcome)
    return next(
        (
            column
            for (start, number), column in OUTCOMES.items()
            if section and section[1] == number and outcome.startswith(start)
        ),
        None,
    )


def _count(value: str) -> int | None:
    """A count as StatsWales writes it, or None for one held back, left blank."""
    if not value.strip():
        return None
    number = marked_number_or_none(value)
    if number is None:
        raise ValueError(_changed(f"a count reads '{value}'"))
    return int(number)


def _changed(what: str) -> str:
    """Say that StatsWales's table has changed, and what was found."""
    return (
        "StatsWales's homelessness figures could not be read: "
        f"{what}. They may have moved or changed."
    )
