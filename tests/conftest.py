"""Shared test set-up."""

import logging
from collections.abc import Iterator

import connector_fakes as fakes
import pytest
import requests

from uk_open_data import _http
from uk_open_data.analyses import (
    _deprivation,
    clear_caches,
    reach_connectivity,
    reach_rural_urban,
)
from uk_open_data.connector import analyses, maps, places
from uk_open_data.postcodes import build_postcode_table, install_postcode_table, offline


@pytest.fixture(autouse=True)
def ask_each_source_once(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Make every request once, without waiting, so a fake answer is not retried.

    A live check asks the real sources as the package does, so it keeps the
    package's own retries.
    """
    if request.node.get_closest_marker("live"):
        return
    monkeypatch.setattr(_http, "ATTEMPTS", 1)
    monkeypatch.setattr(_http, "WAIT_SECONDS", 0)


@pytest.fixture(autouse=True)
def empty_data_dir(tmp_path, monkeypatch):
    """Point downloaded data at an empty folder, so no test sees a real table."""
    folder = tmp_path / "kindtech-data"
    monkeypatch.setenv(offline.DATA_DIR_VARIABLE, str(folder))
    return folder


@pytest.fixture(autouse=True)
def no_outlines_from_the_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stand in for the boundary service, which no test may ask, as if it were down."""

    def down(*args: object, **kwargs: object) -> None:
        raise requests.ConnectionError("the boundary service is not asked in tests")

    monkeypatch.setattr(maps, "load_map_boundaries", down)


@pytest.fixture(autouse=True)
def outlines_log_put_back() -> Iterator[None]:
    """Undo what a test did to the logger of the code that asks for outlines."""
    log = logging.getLogger(maps.OUTLINES_LOGGER)
    handlers, propagate = list(log.handlers), log.propagate
    yield
    log.handlers[:] = handlers
    log.propagate = propagate


@pytest.fixture
def england(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Replace the deprivation download with a small England and a small Wales."""
    places.clear_cache()
    monkeypatch.setattr(_deprivation, "load_imd", fakes.load_imd)
    yield
    places.clear_cache()


@pytest.fixture
def connectivity(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace the connectivity scores with fourteen invented neighbourhoods."""
    monkeypatch.setattr(
        reach_connectivity, "load_connectivity", fakes.connectivity_frame
    )


@pytest.fixture
def rural_urban(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace the rural-urban classes with fourteen invented neighbourhoods."""
    monkeypatch.setattr(reach_rural_urban, "load_rural_urban", fakes.rural_urban_frame)


@pytest.fixture
def analysis_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    """Swap the analysis engine for a fake with two analyses, one without counts."""
    monkeypatch.setattr(analyses, "engine", fakes.fake_engine())


@pytest.fixture
def leaky_analysis_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    """Install a fake analysis engine that repeats an input value in its result."""
    monkeypatch.setattr(analyses, "engine", fakes.fake_engine(leak=True))


@pytest.fixture
def postcode_table(tmp_path, empty_data_dir) -> None:
    """Install a three-postcode table, so postcodes are placed on this machine."""
    source = tmp_path / "lookup.csv"
    source.write_text(fakes.POSTCODE_LOOKUP_CSV, encoding="utf-8")
    packed = tmp_path / "postcodes.ktpc.gz"
    build_postcode_table(source, packed, "May 2026")
    install_postcode_table(packed)


@pytest.fixture(autouse=True)
def fresh_public_figures():
    """Start and end every test with no public figures kept from another test."""
    clear_caches()
    yield
    clear_caches()
