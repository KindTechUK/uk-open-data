"""Pages on gov.uk, read through its content API.

Departments publish their statistics as files attached to a gov.uk page, at
addresses that change with each edition. The content API, which needs no key,
describes a page as JSON, with the files attached to it, so a loader can find
the file it wants without knowing its address.
"""

from collections.abc import Mapping
from typing import Any

from uk_open_data import _http

_PAGES = "www.gov.uk/"
_CONTENT = "www.gov.uk/api/content/"


def content_url(page_url: str) -> str:
    """The address of a gov.uk page in the content API.

    Example: https://www.gov.uk/government/x becomes
    https://www.gov.uk/api/content/government/x.
    """
    return page_url.replace(_PAGES, _CONTENT, 1)


def page(page_url: str) -> dict[str, Any]:
    """Fetch a gov.uk page as the content API describes it.

    Returns:
        The page's description, or an empty one when the answer is not one.

    Raises:
        requests.RequestException: If the page cannot be fetched.
    """
    described = _http.get(content_url(page_url)).json()
    return described if isinstance(described, dict) else {}


def attachments(described: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The files attached to a page, each with its ``title`` and ``url``.

    Returns:
        Each attachment the page lists, or none when it lists none in the way
        the content API does.
    """
    try:
        listed = list(described["details"]["attachments"])
    except (KeyError, TypeError):
        return []
    return [attachment for attachment in listed if isinstance(attachment, dict)]
