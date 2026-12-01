"""Reach against connectivity, on invented scores and a small England and Wales.

The fourteen neighbourhoods and their residents are in ``connector_fakes``. By
public transport, the least-connected fifth is Lewisham 001A and 001B and Rhyl
West 2. On foot, it is Lewisham 002A, Bristol 001B and Ely 6.
"""

import json
from typing import Any

import connector_fakes as fakes
import pytest
from working_checks import check_working

from uk_open_data._kept import kept_file, table_columns, write_kept
from uk_open_data.analyses import (
    AnalysisInputError,
    AnalysisResult,
    _deprivation,
    reach_connectivity,
    run_analysis,
)
from uk_open_data.connectivity import api as connectivity_api

pytestmark = pytest.mark.usefixtures("england", "connectivity")

# People in Lewisham's four neighbourhoods: 80 in its two least connected by
# public transport, 12 in fifth 3 and 8 in fifth 5.
LEWISHAM = [
    {"lsoa_code": "E01000001", "count": 48},
    {"lsoa_code": "E01000002", "count": 32},
    {"lsoa_code": "E01000003", "count": 12},
    {"lsoa_code": "E01000004", "count": 8},
]


def _run(rows: list[dict], **options: Any) -> AnalysisResult:
    """Run the analysis on neighbourhood counts, or on postcodes."""
    return run_analysis("reach-connectivity", rows, options=options)


def _value(result: AnalysisResult, figure_id: str) -> Any:
    """A figure's value."""
    return result.figure(figure_id).value


def _source_ids(result: AnalysisResult) -> list[str]:
    """The ids of the sources a result cites."""
    return [source.id for source in result.sources]


def _with_scores(monkeypatch: pytest.MonkeyPatch, *changed: tuple) -> None:
    """Serve the invented scores with some neighbourhoods' scores changed."""
    by_code = {row[0]: row for row in fakes.CONNECTIVITY}
    by_code.update({row[0]: row for row in changed})
    frame = fakes.connectivity_frame(tuple(by_code.values()))
    monkeypatch.setattr(reach_connectivity, "load_connectivity", lambda: frame)


def test_counts_in_one_council_are_compared_with_its_residents() -> None:
    result = _run(LEWISHAM)

    # Lewisham's residents: 1,500 and 1,700 in fifth 1, 1,800 in fifth 3 and
    # 2,000 in fifth 5, of 7,000.
    assert _value(result, "share_least_connected_20") == 80.0
    assert _value(result, "catchment_share_least_connected_20") == 45.7
    assert _value(result, "reach_per_1000_least_connected_20") == 25.0
    assert _value(result, "reach_per_1000_elsewhere") == 5.26
    assert result.table("by_fifth").rows == [
        {
            "connectivity_fifth": 1,
            "people": 80,
            "share_of_people": 80.0,
            "residents": 3200,
            "share_of_residents": 45.7,
            "people_per_1000": 25.0,
            "suppressed": False,
        },
        {
            "connectivity_fifth": 2,
            "people": 0,
            "share_of_people": 0.0,
            "residents": 0,
            "share_of_residents": 0.0,
            "people_per_1000": None,
            "suppressed": False,
        },
        {
            "connectivity_fifth": 3,
            "people": 12,
            "share_of_people": 12.0,
            "residents": 1800,
            "share_of_residents": 25.7,
            "people_per_1000": 6.67,
            "suppressed": False,
        },
        {
            "connectivity_fifth": 4,
            "people": 0,
            "share_of_people": 0.0,
            "residents": 0,
            "share_of_residents": 0.0,
            "people_per_1000": None,
            "suppressed": False,
        },
        {
            "connectivity_fifth": 5,
            "people": 8,
            "share_of_people": 8.0,
            "residents": 2000,
            "share_of_residents": 28.6,
            "people_per_1000": 4.0,
            "suppressed": False,
        },
    ]
    assert result.answer == (
        "Of your people in the area you serve, 80.0% live in the "
        "least-connected fifth of neighbourhoods in England and Wales by "
        "public transport. Of everyone who lives in that area, 45.7% do, so "
        "you reach those neighbourhoods more than their share."
    )
    assert _source_ids(result) == ["dft-connectivity-2025", "iod-2025"]
    assert result.map is not None
    check_working(result)


def test_mode_chooses_the_score_ranked() -> None:
    result = _run(LEWISHAM, mode="walking")

    # On foot, only Lewisham 002A, with 12 people and 1,800 residents, is in
    # the least-connected fifth.
    assert _value(result, "share_least_connected_20") == 12.0
    assert _value(result, "catchment_share_least_connected_20") == 25.7
    measure = next(c for c in result.choices if c.id == "connectivity_measure")
    assert measure.value == (
        "DfT transport connectivity metric 2025, overall score on foot"
    )
    with pytest.raises(AnalysisInputError) as caught:
        _run(LEWISHAM, mode="boat")
    assert caught.value.option == "mode"
    # A list, as a call through the connector can send, is refused the same way.
    with pytest.raises(AnalysisInputError) as listed:
        _run(LEWISHAM, mode=["walking"])
    assert listed.value.option == "mode"
    assert str(caught.value) == (
        "'How people travel' must be one of: walking, cycling, "
        "public_transport, driving, all_modes."
    )


def test_england_and_wales_are_ranked_together() -> None:
    rows = [
        {"lsoa_code": "E01000001", "count": 30},
        {"lsoa_code": "W01001741", "count": 20},
    ]

    result = _run(rows, catchment="England and Wales")

    # Fifth 1 holds Lewisham 001A and 001B (1,500 and 1,700 residents) and
    # Rhyl West 2 (1,745), of the 23,957 residents of the fourteen.
    assert _value(result, "share_least_connected_20") == 60.0
    assert _value(result, "catchment_share_least_connected_20") == 20.6
    assert [row["residents"] for row in result.table("by_fifth").rows] == [
        4945,
        4402,
        5310,
        5400,
        3900,
    ]
    assert set(_source_ids(result)) == {
        "dft-connectivity-2025",
        "iod-2025",
        "wimd-2025",
        "nomis-nm_2014_1",
    }
    assert result.map is None


def test_an_english_charity_reads_no_welsh_files(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[str] = []

    def load_imd(nation: str = "UK", year: int | None = None) -> Any:
        asked.append(nation)
        return fakes.load_imd(nation, year)

    monkeypatch.setattr(_deprivation, "load_imd", load_imd)

    result = _run(LEWISHAM)

    assert asked == ["England"]
    assert "wimd-2025" not in _source_ids(result)


def test_tied_scores_share_the_lower_fifth(monkeypatch: pytest.MonkeyPatch) -> None:
    # Newcastle upon Tyne 001A scores 12 by public transport, as Lewisham 001B
    # does at the cut, so both are in fifth 1, which then holds four.
    _with_scores(monkeypatch, ("E01000005", 12.0, 30.0))

    result = _run(
        [
            {"lsoa_code": "E01000005", "count": 20},
            {"lsoa_code": "E01000006", "count": 10},
        ]
    )

    fifths = {
        row["geography_code"]: row["connectivity_fifth"]
        for row in result.table("by_neighbourhood").rows
    }
    assert fifths == {"E01000005": 1, "E01000006": 4}
    least = next(c for c in result.choices if c.id == "least_connected")
    assert least.value == (
        "Fifth 1: the least-connected fifth of neighbourhoods in England and "
        "Wales (4 of 14)"
    )


def test_people_in_an_unscored_neighbourhood_are_left_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _with_scores(monkeypatch, ("E01000003", None, None))

    result = _run(LEWISHAM)

    assert _value(result, "people_located") == 88
    assert _value(result, "share_least_connected_20") == 90.9
    assert (
        "12 people were placed outside England and Wales, or in a neighbourhood "
        "with no connectivity score (for example a 2011 code). They are left out."
    ) in result.warnings


def test_small_counts_are_hidden() -> None:
    rows = [
        {"lsoa_code": "E01000001", "count": 2},
        {"lsoa_code": "E01000003", "count": 20},
        {"lsoa_code": "E01000004", "count": 10},
    ]

    result = _run(rows)

    people = [row["people"] for row in result.table("by_fifth").rows]
    # The 2 in fifth 1, and the smallest other count with it, so neither can
    # be worked out from the total.
    assert people == [None, 0, 20, 0, None]
    assert result.figure("share_least_connected_20").suppressed
    assert result.figure("reach_per_1000_least_connected_20").suppressed
    assert "The share of your people who do is hidden" in result.answer


def test_scotland_is_not_covered() -> None:
    with pytest.raises(AnalysisInputError) as caught:
        _run(LEWISHAM, catchment="Scotland")

    assert caught.value.option == "catchment"
    assert str(caught.value) == (
        "The connectivity scores do not cover Scotland. Name an area in England "
        "or Wales."
    )


@pytest.mark.usefixtures("postcode_table")
def test_result_never_holds_a_postcode() -> None:
    rows = [{"postcode": fakes.SECRET_POSTCODE}] * 12

    result = _run(rows)

    dumped = json.dumps(result.to_dict())
    assert fakes.SECRET_POSTCODE not in dumped
    assert fakes.SECRET_POSTCODE.replace(" ", "") not in dumped
    assert _value(result, "people_located") == 12


def _read_kept_scores(monkeypatch: pytest.MonkeyPatch) -> None:
    """Read the scores as the package does, from a copy kept on this machine."""
    monkeypatch.setattr(
        reach_connectivity, "load_connectivity", connectivity_api.load_connectivity
    )


def test_scores_kept_on_this_machine_are_cited_as_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _read_kept_scores(monkeypatch)
    write_kept(
        connectivity_api.CONNECTIVITY_FOLDER,
        connectivity_api.KEPT_NAME,
        connectivity_api.CONNECTIVITY_FILE_FORMAT,
        "invented for a test.",
        {"columns": table_columns(fakes.connectivity_frame())},
    )

    result = _run(LEWISHAM)

    connectivity = next(s for s in result.sources if s.id == "dft-connectivity-2025")
    assert connectivity.edition.endswith(
        "A copy kept on this machine, invented for a test."
    )
    assert "Read the connectivity scores kept on this machine" in [
        step.title for step in result.working
    ]


def test_scores_kept_on_this_machine_that_cannot_be_read_are_an_input_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _read_kept_scores(monkeypatch)
    path = kept_file(connectivity_api.CONNECTIVITY_FOLDER, connectivity_api.KEPT_NAME)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json", encoding="utf-8")

    with pytest.raises(AnalysisInputError) as caught:
        _run(LEWISHAM)

    assert str(caught.value) == (
        "The connectivity scores kept on this machine could not be read. Fetch "
        "them again with uk_open_data.connectivity.download_connectivity()."
    )
