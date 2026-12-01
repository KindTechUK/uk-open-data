"""Need figures published for bigger areas, shared out to the councils in them.

The figures are invented. How they are shared comes from the residents of each
part of a council at the 2021 Census, as ONS published them, which ship with
the package (``areas.local_authority_lookup``).
"""

import pytest
from need_fakes import NOTE

from uk_open_data.analyses import (
    AnalysisInputError,
    AnalysisResult,
    Source,
    _need,
    run_analysis,
)
from uk_open_data.analyses.access_distance import keep_centres
from uk_open_data.analyses.need_reach import keep_need_figures
from uk_open_data.areas import local_authority_lookup

STAND_IN = "shared_stand_in"
ORIGIN = "The invented publisher"
SOURCE = Source(
    id="stand-in-area-figures",
    name="People counted by area (invented)",
    publisher="An invented publisher",
    url="https://example.invalid/areas",
    licence="Open Government Licence v3.0",
    edition="Invented for a test",
    used_for="People you are trying to reach.",
)
# Community safety partnerships: Bournemouth and Poole lie in Bournemouth,
# Christchurch and Poole (BCP). Dorset's partnership covers Dorset and
# Christchurch, which is now in BCP.
BOURNEMOUTH, POOLE, DORSET_PARTNERSHIP = "E22000063", "E22000067", "E22000367"
DORSET_PARTNERSHIP_FIGURES = (
    (BOURNEMOUTH, "Bournemouth", 200.0),
    (POOLE, "Poole", 300.0),
    (DORSET_PARTNERSHIP, "Dorset", 1000.0),
)
BCP, DORSET, HARTLEPOOL = "E06000058", "E06000059", "E06000001"
CAMBRIDGESHIRE, PETERBOROUGH = "E10000003", "E06000031"
HACKNEY, CITY_OF_LONDON = "E09000012", "E09000001"
LEICESTERSHIRE, RUTLAND = "E10000018", "E06000017"
CAMBRIDGESHIRE_DISTRICTS = [
    "E07000008",  # Cambridge
    "E07000009",  # East Cambridgeshire
    "E07000010",  # Fenland
    "E07000011",  # Huntingdonshire
    "E07000012",  # South Cambridgeshire
]
COUNCILS = [
    BCP,
    DORSET,
    HARTLEPOOL,
    PETERBOROUGH,
    *CAMBRIDGESHIRE_DISTRICTS,
    HACKNEY,
    CITY_OF_LONDON,
    RUTLAND,
]


@pytest.fixture(autouse=True)
def places() -> None:
    """Keep residents and centres for the councils, so nothing is fetched."""
    keep_need_figures(
        "residents", tuple((code, code, 100000) for code in COUNCILS), NOTE
    )
    keep_centres(
        tuple((code, 52.0 + i / 10, -1.0) for i, code in enumerate(COUNCILS)), NOTE
    )


def _offer(
    monkeypatch: pytest.MonkeyPatch,
    area: str,
    rows: tuple[tuple[str, str, float], ...],
    missing: tuple[tuple[str, str], ...] = (),
    included_in: tuple[tuple[str, str], ...] = (),
) -> None:
    """Offer a need whose invented figures are for a bigger kind of area."""
    measure = _need.Measure(
        id=STAND_IN,
        label="People counted (invented)",
        source=SOURCE,
        fetch=lambda: _need.Figures(rows, missing=missing),
        origin=ORIGIN,
        nations=("E",),
        reason="It counts the people the charity helps.",
        caveat="The figures are invented.",
        area=area,
        included_in=included_in,
    )
    monkeypatch.setitem(_need.MEASURES, STAND_IN, measure)


def _run(councils: list[str], catchment: list[str] | None = None) -> AnalysisResult:
    """Run need-reach with a little reach in each council given.

    The area compared is the councils given, or ``catchment`` when given.
    """
    rows = [{"local_authority": code, "count": 10} for code in councils]
    return run_analysis(
        "need-reach",
        rows,
        options={"need": STAND_IN, "catchment": catchment or councils},
    )


def _need_by_council(result: AnalysisResult) -> dict[str, int]:
    """Each council's need, as the result's table gives it."""
    table = result.table("by_local_authority")
    return {row["geography_code"]: row["people_in_need"] for row in table.rows}


def test_a_partnership_count_is_shared_among_its_councils(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _offer(monkeypatch, "community_safety_partnership", DORSET_PARTNERSHIP_FIGURES)

    result = _run([BCP, DORSET])

    # BCP takes Bournemouth's and Poole's whole, and Christchurch's share of
    # Dorset's partnership: 50,141 of its 429,720 residents.
    assert _need_by_council(result) == {BCP: 617, DORSET: 883}


def test_a_county_count_is_shared_among_its_districts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _offer(
        monkeypatch,
        "county",
        (
            (CAMBRIDGESHIRE, "Cambridgeshire", 1000.0),
            (PETERBOROUGH, "Peterborough", 500.0),
        ),
    )

    result = _run([*CAMBRIDGESHIRE_DISTRICTS, PETERBOROUGH])

    # Cambridgeshire's 678,848 residents: Cambridge 145,674, East
    # Cambridgeshire 87,762, Fenland 102,462, Huntingdonshire 180,832 and South
    # Cambridgeshire 162,118. Peterborough is a whole upper-tier council.
    assert _need_by_council(result) == {
        "E07000008": 215,
        "E07000009": 129,
        "E07000010": 151,
        "E07000011": 266,
        "E07000012": 239,
        PETERBOROUGH: 500,
    }


def test_a_council_in_an_area_with_no_figure_is_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A figure for every partnership in England but Dorset's, as a publisher's
    # table would list them all.
    every_other = {
        (part.area_code, part.area_name, 100.0)
        for part in local_authority_lookup("community_safety_partnership")
        if part.area_code.startswith("E") and part.area_code != DORSET_PARTNERSHIP
    }
    _offer(
        monkeypatch,
        "community_safety_partnership",
        tuple(sorted(every_other)),
        missing=((DORSET_PARTNERSHIP, "Dorset"),),
    )
    named = (
        f"{ORIGIN} has no figures for 1 community safety partnership: Dorset. So "
        "these local authorities are left out of the comparison: Bournemouth, "
        "Christchurch and Poole; Dorset."
    )

    result = _run([HARTLEPOOL])
    with pytest.raises(AnalysisInputError) as caught:
        # Some reach in Hartlepool, so the run gets as far as the area named.
        _run([HARTLEPOOL, BCP], catchment=[BCP])

    assert named in result.warnings
    # BCP has figures for two of its three partnerships, but is never
    # part-counted.
    assert str(caught.value).startswith(named)


def test_shared_figures_are_shown_and_cited(monkeypatch: pytest.MonkeyPatch) -> None:
    _offer(monkeypatch, "community_safety_partnership", DORSET_PARTNERSHIP_FIGURES)

    result = _run([BCP, DORSET])

    shared = next(
        step
        for step in result.working
        if step.title == "Shared the figures out to councils"
    )
    assert shared.detail.startswith(
        "The need figures are for 3 community safety partnerships."
    )
    assert shared.detail.endswith("The figures of 2 councils are estimates.")
    assert "ons-local-authority-lookups" in [source.id for source in result.sources]


def test_a_figure_that_includes_another_area_is_shared_with_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hackney = (HACKNEY, "Hackney", 1000.0)
    city_in_hackney = ((CITY_OF_LONDON, HACKNEY),)
    _offer(monkeypatch, "county", (hackney,), included_in=city_in_hackney)
    shared = _run([HACKNEY, CITY_OF_LONDON])
    _offer(
        monkeypatch,
        "county",
        (hackney, (CITY_OF_LONDON, "City of London", 40.0)),
        included_in=city_in_hackney,
    )
    listed = _run([HACKNEY, CITY_OF_LONDON])

    # Hackney's 259,146 residents and the City of London's 8,583, of 267,729.
    assert _need_by_council(shared) == {HACKNEY: 968, CITY_OF_LONDON: 32}
    assert (
        f"{ORIGIN}'s figures count City of London in Hackney, so each pair was "
        "shared out as one area."
    ) in next(
        step.detail
        for step in shared.working
        if step.title == "Shared the figures out to councils"
    )
    # A City of London with a figure of its own takes it, so no one is
    # counted twice.
    assert _need_by_council(listed) == {HACKNEY: 1000, CITY_OF_LONDON: 40}


def test_an_area_is_never_given_a_figure_for_an_area_the_lookup_lacks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Leicestershire's figure, which includes Rutland's, under a code the
    # lookup does not have, and a figure for every other upper-tier council.
    every_other = {
        (part.area_code, part.area_name, 100.0)
        for part in local_authority_lookup("county")
        if part.area_code.startswith("E")
        and part.area_code not in (LEICESTERSHIRE, RUTLAND)
    }
    unknown = ("E10000099", "Leicestershire, on a code of its own", 500.0)
    _offer(
        monkeypatch,
        "county",
        tuple(sorted({*every_other, unknown})),
        included_in=((RUTLAND, unknown[0]),),
    )

    with pytest.raises(AnalysisInputError) as caught:
        _run([HARTLEPOOL, RUTLAND], catchment=[RUTLAND])

    # Rutland is left out, never given the whole of Leicestershire's figure.
    assert str(caught.value).startswith(
        f"{ORIGIN} has no figures for 2 upper-tier councils: Leicestershire; "
        "Rutland. So these local authorities are left out of the comparison:"
    )
