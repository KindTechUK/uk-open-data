"""
Education statistics from the Department for Education

Loads figures from Explore education statistics through the Department for
Education's statistics API: pupil absence, attainment, special educational
needs, children in need and more, for England, by council and other areas.

    >>> from uk_open_data.education import (
    ...     list_data_sets,
    ...     list_publications,
    ...     load_education,
    ... )
    >>> list_publications()[["id", "title"]]
    >>> list_data_sets("cbbd299f-8297-44bc-92ac-558bcf51f8ad")
    >>> absence = load_education("019d209c-08dc-74b6-9edb-52d521406fcf")

The API answers with ids, which the loader turns into names and codes with the
data set's own description of itself. It reads the newest version of a data
set. A figure DfE holds back, or that does not apply, is missing, never zero.

Published by the Department for Education under the Open Government Licence
v3.0, unless a data set says otherwise:
https://explore-education-statistics.service.gov.uk/
"""

import logging
from collections.abc import Iterable
from typing import Any

from uk_open_data import _http
from uk_open_data._frames import dicts_to_frame, get_native_namespace

logger = logging.getLogger(__name__)

API_URL = "https://api.education.gov.uk/statistics/v1"
API_DOCS = "https://api.education.gov.uk/statistics/docs/"
# The most results the API gives in one page of each kind.
PUBLICATIONS_PAGE_SIZE = 40
DATA_SETS_PAGE_SIZE = 20
QUERY_PAGE_SIZE = 10000
# DfE's symbols for a figure it does not give: not applicable (z), not
# available (x, and the older :), held back to protect people (c), rounds to 0
# but is not 0 (low or k, and the older ~), and of low reliability (u).
SYMBOLS = frozenset({"z", "x", ":", "c", "low", "k", "~", "u"})
# Levels whose rows are schools and other organisations, not areas: schools,
# providers, institutions, multi-academy trusts and sponsors.
ORGANISATIONS = frozenset({"SCH", "PROV", "INST", "MAT", "SPON"})


def list_publications() -> Any:
    """List the publications whose data sets the statistics API offers.

    Returns:
        A pandas or polars DataFrame, whichever is installed, with one row per
        publication: ``id``, which :func:`list_data_sets` takes, ``title``,
        ``summary`` and ``last_published``, the time DfE last published it,
        such as "2026-10-15T08:30:05+00:00".

    Raises:
        requests.RequestException: If the API cannot be reached or answers
            with an error.
    """
    publications = _every_page(f"{API_URL}/publications", {}, PUBLICATIONS_PAGE_SIZE)
    return dicts_to_frame(
        [
            {
                "id": publication["id"],
                "title": publication["title"],
                "summary": publication["summary"],
                "last_published": publication["lastPublished"],
            }
            for publication in publications
        ]
    )


def list_data_sets(publication: str) -> Any:
    """List a publication's data sets, with what each offers.

    Args:
        publication: The publication's id, as :func:`list_publications` gives
            it.

    Returns:
        A pandas or polars DataFrame, whichever is installed, with one row per
        data set: ``id``, which :func:`load_education` takes, ``title``,
        ``geographic_levels``, ``first_period``, ``last_period``, ``filters``
        and ``indicators``. Levels, filters and indicators are lists of names,
        such as ``["Local authority", "National", "Regional"]``. Time periods
        are named as :func:`load_education` takes them, such as "2024/25".

    Raises:
        requests.RequestException: If the API cannot be reached or answers
            with an error, as it does for a publication it does not have.
    """
    url = f"{API_URL}/publications/{publication}/data-sets"
    return dicts_to_frame(
        [_data_set(data_set) for data_set in _every_page(url, {}, DATA_SETS_PAGE_SIZE)]
    )


def load_education(
    data_set: str,
    level: str = "LA",
    time_period: str | None = None,
    indicators: str | Iterable[str] | None = None,
) -> Any:
    """Load one time period of a data set, for every area at one level.

    It reads the data set's newest version, and names that version in each
    request, so every page comes from the same version.

    Args:
        data_set: The data set's id, as :func:`list_data_sets` gives it.
        level: The level of the areas, by its code or its name. By default
            "LA", or "Local authority": the upper-tier councils. Others include
            "NAT" for England, "REG" for regions, "LAD" for local authority
            districts and "PCON" for parliamentary constituencies.
        time_period: The time period, named as :func:`list_data_sets` names
            it, such as "2024/25" or "2026 Week 45", or as period|code, such
            as "2024/2025|AY". By default, the latest, which DfE names as the
            last period of the newest version.
        indicators: The indicators to load, by name or id. By default, every
            one the data set has.

    Returns:
        A pandas or polars DataFrame, whichever is installed, with one row per
        area and combination of filters: ``geography_code`` and
        ``geography_name``, as DfE gives them; ``level``, the level's code;
        ``time_period``; one column per filter, named by the filter and
        holding its options' names; then one column per indicator, named by
        the indicator and holding numbers. A column whose name is taken has
        the id after it, such as "Pupils (emgou)". A figure DfE marks with a
        symbol, because it holds it back or it does not apply, is missing
        (null), never zero; so is any other value that is not a number, which
        is logged. An indicator none of whose values is a number, such as a
        date, keeps its text.

    Raises:
        ValueError: If the data set has no published version; if it does not
            offer the level, the time period or an indicator asked for, or no
            indicator is asked for, when the message says what it offers; if
            a time period's name fits periods of more than one kind; or if the
            level's rows are schools or other organisations, which this does
            not read yet.
        requests.RequestException: If the API cannot be reached or answers
            with an error, as it does for a data set it does not have.
    """
    url = f"{API_URL}/data-sets/{data_set}"
    latest = _latest_version(data_set, _http.get(url).json())
    # The newest version, named in every request, so the meta that turns ids
    # into names is the meta of the figures, even if a new version comes out.
    version = {"dataSetVersion": latest["version"]}
    meta = _http.get(f"{url}/meta", params=version).json()
    chosen_level = _level(meta["geographicLevels"], level)
    period = _period(
        meta["timePeriods"],
        latest["timePeriods"]["end"] if time_period is None else time_period,
    )
    chosen = _indicators(meta["indicators"], indicators)
    query = {
        **version,
        "geographicLevels.eq": chosen_level["code"],
        "timePeriods.eq": f"{period['period']}|{period['code']}",
        "indicators": [indicator["id"] for indicator in chosen],
    }
    results = _every_page(f"{url}/query", query, QUERY_PAGE_SIZE)
    return _table(meta, chosen_level["code"], period["label"], chosen, results)


def _every_page(
    url: str, query: dict[str, Any], page_size: int
) -> list[dict[str, Any]]:
    """Ask for every page of a listing or query, and return all their results."""
    results: list[dict[str, Any]] = []
    page = pages = 1
    while page <= pages:
        params = {**query, "page": page, "pageSize": page_size}
        answer = _http.get(url, params=params).json()
        results.extend(answer["results"])
        pages = answer["paging"]["totalPages"]
        page += 1
    return results


def _data_set(data_set: dict[str, Any]) -> dict[str, Any]:
    """Describe a data set by its newest version, as a row of the listing."""
    latest = data_set.get("latestVersion") or {}
    periods = latest.get("timePeriods") or {}
    return {
        "id": data_set["id"],
        "title": data_set["title"],
        "geographic_levels": latest.get("geographicLevels", []),
        "first_period": periods.get("start"),
        "last_period": periods.get("end"),
        "filters": latest.get("filters", []),
        "indicators": latest.get("indicators", []),
    }


def _latest_version(data_set: str, entry: dict[str, Any]) -> dict[str, Any]:
    """The data set's newest version, from its entry.

    Raises:
        ValueError: If it has none, as for a data set DfE has withdrawn.
    """
    latest = entry.get("latestVersion")
    if not latest:
        msg = (
            f"DfE's data set {data_set} ({entry.get('title')}) has no published "
            "version to load."
        )
        raise ValueError(msg)
    return latest


def _level(offered: list[dict[str, Any]], wanted: str) -> dict[str, Any]:
    """The level asked for, by its code or name.

    Raises:
        ValueError: If the data set does not offer it, or its rows are schools
            or other organisations rather than areas.
    """
    level = _choose("level", wanted, offered, ("code", "label"))
    if level["code"] in ORGANISATIONS:
        msg = (
            f"The level {wanted!r} lists schools or other organisations, not "
            "areas, and load_education does not read it yet."
        )
        raise ValueError(msg)
    return level


def _period(offered: list[dict[str, Any]], wanted: str) -> dict[str, Any]:
    """The time period named by its label, such as "2024/25", or as period|code.

    Raises:
        ValueError: If no time period has the name, or the label names time
            periods of more than one kind, such as an academic and a financial
            year. The message names what the data set offers.
    """
    found = [
        period
        for period in offered
        if wanted in (period["label"], f"{period['period']}|{period['code']}")
    ]
    if len(found) == 1:
        return found[0]
    if found:
        named = ", ".join(f"{period['period']} ({period['code']})" for period in found)
        msg = (
            f"The time period {wanted!r} could be {named}. Choose one as "
            f"period|code, such as '{found[0]['period']}|{found[0]['code']}'."
        )
        raise ValueError(msg)
    named = ", ".join(period["label"] for period in offered)
    msg = f"The data set offers no time period {wanted!r}. It offers {named}."
    raise ValueError(msg)


def _choose(
    kind: str, wanted: str, offered: list[dict[str, Any]], keys: tuple[str, ...]
) -> dict[str, Any]:
    """Find the option whose value for one of ``keys`` is ``wanted``.

    Raises:
        ValueError: If no option has it. The message names every option.
    """
    for option in offered:
        if any(option.get(key) == wanted for key in keys):
            return option
    named = ", ".join(_name(option, keys) for option in offered)
    msg = f"The data set offers no {kind} {wanted!r}. It offers {named}."
    raise ValueError(msg)


def _name(option: dict[str, Any], keys: tuple[str, ...]) -> str:
    """Name an option by its first key, with the others in brackets."""
    first, *others = (str(option.get(key)) for key in keys)
    return f"{first} ({', '.join(others)})" if others else first


def _indicators(
    offered: list[dict[str, Any]], wanted: str | Iterable[str] | None
) -> list[dict[str, Any]]:
    """The indicators asked for, by name or id, or every one when none is.

    Raises:
        ValueError: If one is not offered, or an empty list is given. The
            message names every indicator the data set offers.
    """
    if wanted is None:
        return offered
    names = [wanted] if isinstance(wanted, str) else list(wanted)
    if not names:
        named = ", ".join(_name(option, ("label", "id")) for option in offered)
        msg = f"Ask for at least one indicator, or None for every one: {named}."
        raise ValueError(msg)
    return [_choose("indicator", name, offered, ("label", "id")) for name in names]


def _table(
    meta: dict[str, Any],
    level: str,
    period: str,
    indicators: list[dict[str, Any]],
    results: list[dict[str, Any]],
) -> Any:
    """Set the results out by name and code, in place of the API's ids."""
    areas = {
        option["id"]: option
        for group in meta["locations"]
        if group["level"]["code"] == level
        for option in group["options"]
    }
    places = [areas.get(result["locations"].get(level), {}) for result in results]
    codes = [place.get("code") for place in places]
    if None in codes:
        logger.warning(
            "%d of the %d rows at level %s have no area code, so their "
            "geography_code is missing.",
            codes.count(None),
            len(codes),
            level,
        )
    columns: dict[str, list[Any]] = {
        "geography_code": codes,
        "geography_name": [place.get("label") for place in places],
        "level": [level] * len(results),
        "time_period": [period] * len(results),
    }
    for facet in meta["filters"]:
        columns[_column(columns, facet)] = _options(facet, results)
    for indicator in indicators:
        values = [result["values"].get(indicator["id"]) for result in results]
        columns[_column(columns, indicator)] = _figures(indicator["label"], values)
    return get_native_namespace().DataFrame(columns)


def _column(columns: dict[str, list[Any]], item: dict[str, Any]) -> str:
    """Name a filter's or indicator's column by its label, and its id if taken."""
    label = item["label"]
    return f"{label} ({item['id']})" if label in columns else label


def _options(facet: dict[str, Any], results: list[dict[str, Any]]) -> list[Any]:
    """Each result's option of one filter, by its name."""
    names = {option["id"]: option["label"] for option in facet["options"]}
    return [names.get(result["filters"].get(facet["id"])) for result in results]


def _figures(indicator: str, values: list[str | None]) -> list[Any]:
    """An indicator's values as numbers, with each of DfE's symbols missing.

    A value that is neither a number nor one of DfE's symbols is missing too,
    and logged. An indicator none of whose values is a number, such as a date,
    keeps its text.
    """
    given = [None if not value or value in SYMBOLS else value for value in values]
    numbers = [_number(value) for value in given]
    if all(number is None for number in numbers):
        return given
    unknown = {
        value
        for value, number in zip(given, numbers, strict=True)
        if value is not None and number is None
    }
    if unknown:
        logger.warning(
            "The indicator %r has values that are not numbers or DfE's symbols, "
            "so they are missing: %s.",
            indicator,
            ", ".join(sorted(unknown)),
        )
    return numbers


def _number(value: str | None) -> float | None:
    """A value as a number, or None when it is not one."""
    if value is None:
        return None
    try:
        return float(value)
    except ValueError:
        return None
