"""Fetching from public sources, the same way for every source.

Every request names the package in its user agent. A request is tried again
when the source is briefly unavailable, and a source that answers with an
error raises, so a failed fetch is never mistaken for an empty answer.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Collection, Mapping
from importlib.metadata import PackageNotFoundError, version
from typing import Any

import requests

# How many times a request is made before it fails, and how long to wait
# before the second try. Each later wait is twice the one before.
ATTEMPTS = 3
WAIT_SECONDS = 1.0
# Answers that mean the source is busy or briefly down, so it is asked again.
RETRY_STATUS = frozenset({429, 500, 502, 503, 504})
TIMEOUT = 60
HOME = "https://github.com/KindTechUK/uk-open-data"


def _user_agent() -> str:
    """Name the package and its version, so a source can tell who is asking."""
    try:
        number = version("uk-open-data")
    except PackageNotFoundError:
        number = "0.0.0"
    return f"uk-open-data/{number} (+{HOME})"


HEADERS = {"User-Agent": _user_agent()}


def get(
    url: str,
    *,
    params: Mapping[str, Any] | None = None,
    timeout: float = TIMEOUT,
    allow: Collection[int] = (),
) -> requests.Response:
    """Ask a source for ``url`` and return its answer.

    Args:
        url: The address to ask.
        params: Query parameters to add to the address.
        timeout: Seconds to wait for each answer.
        allow: Error statuses the caller handles itself, such as 404 for a
            lookup that finds nothing. They are returned, not raised.

    Raises:
        requests.RequestException: If the source cannot be reached, or answers
            with an error status, after every attempt.
    """
    return _ask(requests.get, url, allow, params=params, timeout=timeout)


def post(url: str, *, json: Any, timeout: float = TIMEOUT) -> requests.Response:
    """Send ``json`` to a source and return its answer.

    Raises:
        requests.RequestException: If the source cannot be reached, or answers
            with an error status, after every attempt.
    """
    return _ask(requests.post, url, (), json=json, timeout=timeout)


def _ask(
    send: Callable[..., requests.Response],
    url: str,
    allow: Collection[int],
    **options: Any,
) -> requests.Response:
    """Make a request, trying again while the source is briefly unavailable."""
    for attempt in range(1, ATTEMPTS + 1):
        last = attempt == ATTEMPTS
        try:
            response = send(url, headers=HEADERS, **options)
        except (requests.ConnectionError, requests.Timeout):
            if last:
                raise
        else:
            if last or response.status_code not in RETRY_STATUS:
                if response.status_code not in allow:
                    response.raise_for_status()
                return response
        time.sleep(WAIT_SECONDS * 2 ** (attempt - 1))
    msg = "ATTEMPTS must be at least 1."
    raise ValueError(msg)
