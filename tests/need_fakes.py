"""Fakes shared by the tests of needs read from gov.uk: places, runs and pages.

The places are six councils in England, with invented residents and centres.
Each need analysis runs on two of them, Lewisham and Greenwich.
"""

from typing import Any
from unittest import mock

import pytest
import requests

from uk_open_data.analyses import AnalysisResult
from uk_open_data.analyses.access_distance import keep_centres
from uk_open_data.analyses.need_reach import keep_need_figures

NOTE = "invented for a test."
RESIDENTS = (
    ("E07000066", "Basildon", 190000),
    ("E09000023", "Lewisham", 300000),
    ("E09000011", "Greenwich", 290000),
    ("E08000003", "Manchester", 550000),
    ("E06000014", "York", 200000),
    # The census has Sheffield under its code before April 2025.
    ("E08000019", "Sheffield", 556000),
)
CENTRES = (
    ("E07000066", 51.58, 0.45),
    ("E09000023", 51.45, -0.02),
    ("E09000011", 51.47, 0.05),
    ("E08000003", 53.48, -2.24),
    ("E06000014", 53.96, -1.08),
    # The centres are of today's councils, as the boundary service has them.
    ("E08000039", 53.38, -1.47),
)
# Cardiff, for need figures that cover Wales too.
CARDIFF_RESIDENTS = (("W06000015", "Cardiff", 360000),)
CARDIFF_CENTRE = (("W06000015", 51.50, -3.20),)
COUNCIL_COUNTS = [
    {"local_authority": "Lewisham", "count": 120},
    {"local_authority": "Greenwich", "count": 40},
]
VOLUMES = [
    {"local_authority": "Lewisham", "volume": 1200},
    {"local_authority": "Greenwich", "volume": 300},
]
SITES = [{"latitude": 51.4613, "longitude": -0.0117}]
# Each need analysis, with rows and options it runs on.
RUNS = [
    ("need-reach", COUNCIL_COUNTS, {"catchment_min_share": 1}),
    ("provision-gap", VOLUMES, {}),
    ("access-distance", SITES, {}),
]


def keep_places(
    residents: tuple[tuple[str, str, int], ...] = (),
    centres: tuple[tuple[str, float, float], ...] = (),
) -> None:
    """Keep the residents and centres the need analyses read, so none is fetched.

    Args:
        residents: More places' residents, as code, name and count, for need
            figures that cover places beyond the shared ones.
        centres: Those places' centres, as code, latitude and longitude.
    """
    keep_need_figures("residents", (*RESIDENTS, *residents), NOTE)
    keep_centres((*CENTRES, *centres), NOTE)


def area(result: AnalysisResult) -> str:
    """The area a result compared, as it names it."""
    return next(choice.value for choice in result.choices if choice.id == "catchment")


def serve_gov_uk(
    monkeypatch: pytest.MonkeyPatch,
    pages: dict[str, dict[str, Any]],
    files: dict[str, bytes],
) -> mock.MagicMock:
    """Answer as gov.uk would, for its pages and the files attached to them.

    Args:
        monkeypatch: Stands in for the web request.
        pages: What the content API says of each page, by the page's address
            in the content API.
        files: Each file's bytes, by its address.

    Returns:
        The fake request, to see what was asked. Any other address fails as
        if there were no network.
    """

    def get(url: str, **kwargs: Any) -> mock.MagicMock:
        if url in pages:
            json = mock.MagicMock(return_value=pages[url])
            return mock.MagicMock(status_code=200, json=json)
        if url in files:
            return mock.MagicMock(status_code=200, content=files[url])
        raise requests.ConnectionError(f"not asked in this test: {url}")

    answer = mock.MagicMock(side_effect=get)
    monkeypatch.setattr("uk_open_data._http.requests.get", answer)
    return answer
