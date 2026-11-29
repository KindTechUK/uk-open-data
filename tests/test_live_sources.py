"""Ask every public source the package loads whether it still answers as expected.

The checks marked ``live`` reach the real services, so a normal run leaves them
out. Run them with ``uv run --group dev pytest -m live``; a scheduled workflow
runs them every week. Each check fetches through the package's own download or
load call, which raises when a source has moved or changed its columns, and
keeps what it fetched in the test's own data folder.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import narwhals as nw
import pytest

from uk_open_data import _http
from uk_open_data.analyses import list_datasets
from uk_open_data.analyses.access_distance import download_centres
from uk_open_data.analyses.need_reach import download_need_figures
from uk_open_data.analyses.who_we_miss import download_residents
from uk_open_data.imd import download_imd, load_imd
from uk_open_data.postcodes import download_postcode_table, lookup_postcodes

# A public building's postcode, so nothing about a person is sent.
PUBLIC_POSTCODE = "SW1A 1AA"

# One check for each listed dataset, by its id.
PROBES: dict[str, Callable[[], Any]] = {
    "iod-2025": lambda: download_imd(2025),
    "wimd-2025": lambda: download_imd(2025, "Wales"),
    "nomis-nm_2014_1": lambda: download_imd(2025, "Wales"),
    "nomis-nm_2124_1": lambda: download_need_figures("unemployed"),
    "nomis-nm_2028_1": lambda: download_need_figures("residents"),
    "nomis-nm_2041_1": lambda: download_residents("ethnic_group"),
    "postcodes-io": lambda: lookup_postcodes([PUBLIC_POSTCODE]),
    "ons-postcode-lookup": download_postcode_table,
    "ons-local-authority-centres-2023": download_centres,
    "ons-neighbourhood-centres-2021": lambda: download_centres("neighbourhood"),
    "mysociety-composite-uk-imd": load_imd,
    "wimd-2019": lambda: load_imd(nation="Wales", year=2019),
    "simd-2020": lambda: load_imd(nation="Scotland"),
    "nimdm-2017": lambda: load_imd(nation="Northern Ireland"),
}


def test_every_listed_dataset_has_a_live_check():
    """A dataset cannot join the list without a check that its source answers."""
    assert set(PROBES) == {dataset.source.id for dataset in list_datasets()}


@pytest.mark.live
@pytest.mark.parametrize("dataset_id", sorted(PROBES))
def test_the_source_still_answers(dataset_id: str, monkeypatch: pytest.MonkeyPatch):
    # Ask as the package does outside the tests: again, when a source is busy.
    monkeypatch.setattr(_http, "ATTEMPTS", 3)
    monkeypatch.setattr(_http, "WAIT_SECONDS", 2)

    answer = PROBES[dataset_id]()

    if isinstance(answer, Path):
        assert answer.stat().st_size > 0
    else:
        frame = nw.from_native(answer, eager_only=True)
        assert len(frame) > 0
        if dataset_id == "postcodes-io":
            assert frame["lsoa_code"].to_list()[0]
