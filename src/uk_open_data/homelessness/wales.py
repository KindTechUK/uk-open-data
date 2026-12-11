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
from uk_open_data._frames import dicts_to_frame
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
# Each outcome names its section of the Act, such as "(Section 73)". The
# outcome for all households under a section starts "Eligible"; the one for
# those it ended well for starts otherwise, such as "Successfully relieved".
SECTIONS = {"66": "prevention", "73": "relief", "75": "main_duty"}
ENDED_WELL = {
    "prevention": "successful",
    "relief": "successful",
    "main_duty": "discharged",
}
COLUMNS = tuple(
    column
    for duty, well in ENDED_WELL.items()
    for column in (f"{duty}_households", f"{duty}_{well}")
)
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
    # A copy, so a caller that changes its table does not change the next one.
    if wanted == ALL:
        return table.clone().to_native()
    years = sorted(table["year"].unique().to_list())
    chosen = years[-1] if wanted == LATEST else _held(wanted, years)
    return table.filter(nw.col("year") == chosen).clone().to_native()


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
    """
    reader = csv.DictReader(StringIO(content.decode("utf-8-sig")))
    missing = [
        name
        for name in (VALUE, MEASURE, PERIOD, AREA, OUTCOME)
        if name not in (reader.fieldnames or ())
    ]
    if missing:
        raise ValueError(_changed(f"the table has no column '{missing[0]}'"))
    codes = {
        name: code for code, name in local_authorities().items() if code.startswith("W")
    }
    councils: dict[tuple[str, str], dict[str, Any]] = {}
    for row in reader:
        code = codes.get(row[AREA].strip())
        column = _column(row[OUTCOME])
        if row[MEASURE] != NUMBER or code is None or column is None:
            continue
        council = councils.setdefault(
            (code, row[PERIOD]),
            {
                "geography_code": code,
                "geography_name": row[AREA].strip(),
                "year": row[PERIOD],
            }
            | dict.fromkeys(COLUMNS),
        )
        number = row[VALUE].strip()
        council[column] = int(number) if number.isdigit() else None
    if not councils:
        raise ValueError(_changed("the table lists no council's number of households"))
    return dicts_to_frame(list(councils.values()))


def _column(outcome: str) -> str | None:
    """The loader's column for an outcome, or None for one it does not read."""
    section = _SECTION.search(outcome)
    duty = SECTIONS.get(section[1]) if section else None
    if duty is None:
        return None
    if outcome.startswith("Eligible"):
        return f"{duty}_households"
    return f"{duty}_{ENDED_WELL[duty]}"


def _changed(what: str) -> str:
    """Say that StatsWales's table has changed, and what was found."""
    return (
        "StatsWales's homelessness figures could not be read: "
        f"{what}. They may have moved or changed."
    )
