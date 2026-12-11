"""Fetching from public sources, the same way for every source.

Every request names the package in its user agent. A request is tried again
when the connection fails or drops, or the source says it is busy; a source
that is only slow is not asked again, since it would only be slow again. A
source that answers with an error raises, so a failed fetch is never mistaken
for an empty answer.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Collection, Mapping
from typing import Any

import requests

from uk_open_data import __version__

# How many times a request is made before it fails, and how long to wait
# before the second try. Each later wait is twice the one before.
ATTEMPTS = 3
WAIT_SECONDS = 1.0
# The longest wait a busy source may ask for, in its Retry-After header.
MAX_WAIT_SECONDS = 30.0
# Answers that mean the source is busy or briefly down, so it is asked again.
RETRY_STATUS = frozenset({429, 500, 502, 503, 504})
# Answers that say what was asked for is not there, Not Found and Gone. Unlike
# those above, they will be the same next time.
GONE = frozenset({404, 410})
# The answers that refuse a request (4xx) but say to come back: Request
# Timeout, and Too Many Requests. Every other one will be the same next time.
COME_BACK = frozenset({408, 429})
TIMEOUT = 60
HOME = "https://github.com/KindTechUK/uk-open-data"
# Names the package and its version, so a source can tell who is asking.
HEADERS = {"User-Agent": f"uk-open-data/{__version__} (+{HOME})"}
# Failures that come and go: the connection could not be made, or dropped part
# way through an answer. A refused certificate or a failed proxy is not asked
# again at once, and is listed apart: whether it lasts is for lasting() to say.
_PASSING = (requests.ConnectionError, requests.exceptions.ChunkedEncodingError)
_NOT_RETRIED = (requests.exceptions.SSLError, requests.exceptions.ProxyError)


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


def gone(error: Exception) -> bool:
    """Whether a source answered that what was asked for is not there.

    Asking again will not help, unlike when a source is busy or down. An error
    that carries no answer from a source, such as a refused connection, is not.
    """
    return status(error) in GONE


def lasting(error: Exception) -> bool:
    """Whether asking again would fail the same way.

    A source that refuses a request with a 4xx status, such as Forbidden or
    Not Found, refuses it again next time, unless the status says to come
    back. So does a connection whose certificate is refused. A proxy that
    fails may only be down for a moment, so its failure does not last.
    """
    if isinstance(error, requests.exceptions.SSLError):
        return True
    answered = status(error)
    return answered is not None and 400 <= answered < 500 and answered not in COME_BACK


def status(error: Exception) -> int | None:
    """The status a source answered with, or ``None`` if it gave no answer."""
    return getattr(getattr(error, "response", None), "status_code", None)


def _ask(
    send: Callable[..., requests.Response],
    url: str,
    allow: Collection[int],
    **options: Any,
) -> requests.Response:
    """Make a request, trying again while the source is briefly unavailable."""
    for attempt in range(1, ATTEMPTS + 1):
        last = attempt == ATTEMPTS
        wait = WAIT_SECONDS * 2 ** (attempt - 1)
        try:
            response = send(url, headers=HEADERS, **options)
        except _NOT_RETRIED:
            raise
        except _PASSING:
            if last:
                raise
        else:
            if last or response.status_code not in RETRY_STATUS:
                if response.status_code not in allow:
                    response.raise_for_status()
                return response
            wait = _asked_wait(response) or wait
        time.sleep(wait)
    msg = "ATTEMPTS must be at least 1."
    raise ValueError(msg)


def _asked_wait(response: requests.Response) -> float | None:
    """The wait a busy source asks for in its Retry-After header, in seconds."""
    asked = response.headers.get("Retry-After")
    if not isinstance(asked, str) or not asked.strip().isdigit():
        return None
    return min(float(asked), MAX_WAIT_SECONDS)
