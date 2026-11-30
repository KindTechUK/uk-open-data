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

import logging
import re
from typing import Any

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
        DataFrame (pandas or polars, depending on what's installed).
        Column names are lowercased when *normalize* is True.

    Raises:
        ValueError: If the dataset ID doesn't exist, the response
            can't be parsed, or conflicting geography params are given.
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
    if params:
        from urllib.parse import urlencode

        url = f"{url}?{urlencode(params)}"

    logger.info("Querying NOMIS API: %s", url)

    response = _http.get(url)

    # Check for HTML error page
    if response.text.strip().startswith("<!DOCTYPE html>"):
        msg = (
            f"NOMIS dataset '{dataset_id}' does not exist. "
            "Use list_tables() to browse available datasets."
        )
        raise ValueError(msg)

    try:
        df = _csv_text_to_frame(response.text)
    except Exception as e:
        msg = f"Failed to parse CSV response for '{dataset_id}': {e}"
        raise ValueError(msg) from e

    if len(df) == 25000:
        import warnings

        truncation_msg = (
            "Query returned exactly 25,000 rows and is likely "
            "truncated. Provide a NOMIS UID (uid='0x...') to "
            "retrieve the full table. "
            "See https://www.nomisweb.co.uk/api/v01/help"
        )
        warnings.warn(truncation_msg, stacklevel=2)
        logger.warning(truncation_msg)

    if normalize:
        df = df.rename({c: c.lower() for c in df.columns})

    return nw.to_native(df)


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
