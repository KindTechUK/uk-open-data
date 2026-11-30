"""
KindTech ONS API

Provides a simple interface for accessing ONS data via the NOMIS API.
Returns DataFrames in whatever backend you have installed (pandas or polars).

Examples:
    >>> from uk_open_data.ons import load_ons
    >>>
    >>> # Using a friendly alias
    >>> df = load_ons("population", geography_type="LAD", time="latest")
    >>>
    >>> # Using geography_type (no NOMIS TYPE codes needed)
    >>> df = load_ons("NM_1_1", geography_type="LAD", time="latest")
    >>>
    >>> # Using raw NOMIS TYPE code (still works)
    >>> df = load_ons("NM_1_1", geography="TYPE480", time="latest")
    >>>
    >>> # With filters and column selection
    >>> df = load_ons(
    ...     "NM_1_1",
    ...     geography_type="LAD",
    ...     time="latest",
    ...     measures=20100,
    ...     select=["geography_name", "sex_name", "obs_value"],
    ... )
"""

import csv
import io
import logging
import re
from typing import Any
from urllib.parse import urlencode

import narwhals.stable.v2 as nw

from uk_open_data import _http
from uk_open_data._frames import csv_to_frame, dicts_to_frame
from uk_open_data._mapping import (
    extract_code,
    resolve_dataset_id,
    resolve_nomis_geography,
)

from . import _catalog

NOMIS_BASE_URL = "https://www.nomisweb.co.uk/api/v01"
# Every row Nomis sends can say where it is in the query and how many rows the
# query has. load_ons asks for both, to know when it has every row.
RECORD_COLUMNS = ("RECORD_OFFSET", "RECORD_COUNT")
# More pages than any table needs: Nomis sends 25,000 rows at a time to a
# request without a UID, so this is 10 million rows.
MAX_PAGES = 400

logger = logging.getLogger(__name__)


def _csv_text_to_frame(text: str) -> nw.DataFrame:
    """Parse CSV text into a narwhals DataFrame using the available backend."""
    return nw.from_native(csv_to_frame(text), eager_only=True)


def _dicts_to_frame(data: list[dict]) -> nw.DataFrame:
    """Convert a list of dicts to a narwhals DataFrame."""
    return nw.from_native(dicts_to_frame(data), eager_only=True)


def _extract_year_from_time(time_value: Any) -> int | None:
    """Try to extract a year from a NOMIS time parameter."""
    if time_value is None:
        return None
    s = str(time_value).strip()
    match = re.match(r"^(\d{4})(?:$|\D)", s)
    if match:
        return int(match.group(1))
    return None


def load_ons(
    dataset_id: str,
    geography_type: Any | None = None,
    base_url: str = NOMIS_BASE_URL,
    normalize: bool = True,
    **kwargs: Any,
) -> Any:
    """
    Load data from the ONS NOMIS API.

    Args:
        dataset_id: NOMIS dataset code (e.g., ``"NM_1_1"``) or
            a friendly alias (e.g., ``"population"``).
        geography_type: Geography type code (e.g., ``"LAD"``) or
            ``GeographyType`` enum. Resolved to a NOMIS TYPE code
            automatically. Cannot be used with ``geography=``.
        base_url: NOMIS API base URL.
        normalize: Lowercase column names so they align with
            :func:`~uk_open_data.geo.api.geodata_to_properties`
            (e.g. ``GEOGRAPHY_CODE`` → ``geography_code``).
            Defaults to ``True``.
        **kwargs: Query parameters passed to the NOMIS API.
            Lists are joined with commas.
            Common parameters:

            - ``time`` — ``"latest"``, ``"2021"``, or a range
              ``"2018...2022"`` (NOMIS syntax).
            - ``geography`` — raw NOMIS type (``"TYPE480"``).
              Prefer *geography_type* instead.
            - ``measures`` — measure code (e.g. ``20100``).
            - ``select`` — columns to return (list of strings).

            See https://www.nomisweb.co.uk/api/v01/help

    Returns:
        DataFrame (pandas or polars, depending on what's installed), with
        every row of the table. Without a UID, Nomis sends 25,000 rows at a
        time, so a larger table takes several requests; ``recordlimit``
        asks for fewer. Column names are lowercased when *normalize* is
        True.

    Raises:
        ValueError: If the dataset ID doesn't exist, the response
            can't be parsed, conflicting geography params are given, or
            Nomis does not send the rows asked for next.
        requests.RequestException: If Nomis cannot be reached or answers
            with an error.
        ImportError: If neither pandas nor polars is installed.
    """
    dataset_id = resolve_dataset_id(dataset_id)

    # Resolve geography_type to NOMIS TYPE code
    if geography_type is not None:
        if "geography" in kwargs:
            msg = (
                "Cannot specify both 'geography_type' and "
                "'geography'. Use one or the other."
            )
            raise ValueError(msg)
        geo_code = extract_code(geography_type)
        year = _extract_year_from_time(kwargs.get("time"))
        kwargs["geography"] = resolve_nomis_geography(geo_code, year)

    # Build query params
    params: dict[str, str] = {}
    for key, value in kwargs.items():
        if isinstance(value, list | tuple):
            params[key] = ",".join(str(v) for v in value)
        else:
            params[key] = str(value)

    url = f"{base_url}/dataset/{dataset_id}.data.csv"
    query, added = _with_record_columns(params)
    text = _every_page(url, query, dataset_id)

    try:
        df = _csv_text_to_frame(text)
    except Exception as e:
        msg = f"Failed to parse CSV response for '{dataset_id}': {e}"
        raise ValueError(msg) from e
    df = df.drop([column for column in added if column in df.columns])

    if normalize:
        df = df.rename({c: c.lower() for c in df.columns})

    return nw.to_native(df)


def _with_record_columns(params: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """Add Nomis's record columns to the columns a query chose, if it chose any.

    Returns:
        The query, and the columns added to it, to drop from the answer.
    """
    key = _key(params, "select")
    if key is None:
        return params, []  # Nomis sends every column, these included.
    chosen = {name.strip().upper() for name in params[key].split(",")}
    added = [name for name in RECORD_COLUMNS if name not in chosen]
    if not added:
        return params, []
    return {**params, key: ",".join([params[key], *added])}, added


def _every_page(url: str, params: dict[str, str], dataset_id: str) -> str:
    """Every row Nomis has for a query, as the text of one CSV file.

    Nomis sends at most 25,000 rows at a time to a request without a UID. Each
    row says how many rows the query has, so the next rows are asked for from
    where the last page ended until they have all come. A query with a UID, or
    one that asks for a slice itself with ``recordlimit`` or a negative
    ``recordoffset``, is sent once, as it is.

    Raises:
        ValueError: If the dataset does not exist, or Nomis does not send the
            rows asked for.
    """
    offset_key = _key(params, "recordoffset") or "recordoffset"
    start = _whole_number(params.get(offset_key, "0"), offset_key)
    text = _page(url, params, dataset_id)
    if start < 0 or _key(params, "recordlimit") or _key(params, "uid"):
        return text
    pages = [text]
    read, _, total = _records(text)
    while start + read < total:
        if len(pages) == MAX_PAGES:
            msg = f"'{dataset_id}' has more than {MAX_PAGES} pages of rows."
            raise ValueError(msg)
        page = _page(url, {**params, offset_key: str(start + read)}, dataset_id)
        count, first, _ = _records(page)
        if count == 0 or first != start + read:
            msg = (
                f"Nomis sent the same rows of '{dataset_id}' again, or none, "
                f"when asked for those from row {start + read}."
            )
            raise ValueError(msg)
        pages.append(page.split("\n", 1)[1])
        read += count
    return "".join(page if page.endswith("\n") else f"{page}\n" for page in pages)


def _records(text: str) -> tuple[int, int | None, int]:
    """How many rows a page holds, and where the first is, of how many in all.

    A page without Nomis's record columns counts as the whole query.
    """
    count, first, total = 0, None, 0
    for row in csv.DictReader(io.StringIO(text)):
        if count == 0:
            first = _whole_number(row.get("RECORD_OFFSET") or "0", "RECORD_OFFSET")
            total = _whole_number(row.get("RECORD_COUNT") or "0", "RECORD_COUNT")
        count += 1
    return count, first, total


def _key(params: dict[str, str], name: str) -> str | None:
    """The key a query gives one of Nomis's parameters, whose names ignore case."""
    return next((key for key in params if key.lower() == name), None)


def _whole_number(value: str, name: str) -> int:
    """Read a whole number Nomis was given or sent.

    Raises:
        ValueError: If it is not one.
    """
    try:
        return int(value)
    except ValueError:
        msg = f"{name} must be a whole number, not '{value}'."
        raise ValueError(msg) from None


def _page(url: str, params: dict[str, str], dataset_id: str) -> str:
    """One answer from Nomis, as CSV text.

    Raises:
        ValueError: If Nomis answers with a web page: the dataset does not
            exist, or Nomis could not send the rows.
    """
    shown = {key: value for key, value in params.items() if key.lower() != "uid"}
    logger.info("Querying NOMIS API: %s?%s", url, urlencode(shown))
    text = _http.get(f"{url}?{urlencode(params)}" if params else url).text
    if text.strip().startswith("<!DOCTYPE html>"):
        offset = params.get(_key(params, "recordoffset") or "recordoffset")
        msg = (
            f"Nomis sent a web page instead of the rows of '{dataset_id}' from "
            f"row {offset}."
            if offset is not None
            else f"NOMIS dataset '{dataset_id}' does not exist. "
            "Use list_tables() to browse available datasets."
        )
        raise ValueError(msg)
    return text


def list_tables(
    name: str | None = None,
    source: str | None = None,
) -> Any:
    """
    List available NOMIS datasets, optionally filtered.

    Args:
        name: Substring to filter dataset names (case-insensitive).
        source: Source name to filter by (e.g., "jsa", "aps").

    Returns:
        DataFrame (pandas or polars) with columns: id, name, sourceName.

    Raises:
        ImportError: If neither pandas nor polars is installed.
    """
    if name or source:
        tables = _catalog.find_tables(name=name, source=source)
    else:
        tables = _catalog._tables

    return nw.to_native(_dicts_to_frame(tables))
