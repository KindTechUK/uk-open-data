"""Police recorded crime as the needs the analyses compare by, counted in offences.

ONS publishes offences for community safety partnerships. How they are shared
out comes from the residents of each council at the 2021 Census, as ONS
published them, which ship with the package.
"""

import json
from unittest.mock import MagicMock

import pytest
from need_fakes import COUNCIL_COUNTS, RUNS, area, keep_places, serve_gov_uk
from spreadsheets import ods

from uk_open_data.analyses import AnalysisInputError, AnalysisResult, run_analysis
from uk_open_data.analyses.datasets import download_datasets
from uk_open_data.areas import local_authority_lookup
from uk_open_data.crime import api

EDITION = "/datasets/policeforceareadatatables/yearendingjune2026"
PAGES = {
    f"{api.DATASET_PAGE}/data": {"datasets": [{"uri": EDITION}]},
    f"https://www.ons.gov.uk{EDITION}/data": {
        "description": {"edition": "year ending June 2026"},
        "downloads": [{"file": "pfatables.xlsx"}],
    },
}
FILE = f"https://www.ons.gov.uk/file?uri={EDITION}/pfatables.xlsx"
HEADER = [
    "Police Force Area code",
    "Police Force Area name",
    "Community Safety Partnership code",
    "Community Safety Partnership name",
    "Local Authority code",
    "Local Authority name",
    "Total recorded crime (excluding fraud)",
    "Violence against the person",
]
LEWISHAM, GREENWICH = "E22000208", "E22000196"
DARTFORD_AND_GRAVESHAM = "E22000352"
DARTFORD, GRAVESHAM = "E07000107", "E07000109"
# Kent's partnerships whose crimes ONS records under "Unassigned Kent".
KENT_NOTED = (
    DARTFORD_AND_GRAVESHAM,
    "E22000142",
    "E22000143",
    "E22000148",
    "E22000149",
)
# Invented offences, total and violent: 100 and 40 in every partnership but
# these.
OFFENCES = {
    LEWISHAM: (3000.0, 1200.0),
    GREENWICH: (2500.0, 900.0),
    DARTFORD_AND_GRAVESHAM: (1000.0, 400.0),
}
NEEDS = ["recorded_crime", "violence_against_the_person"]
# Dartford and Gravesham, beyond the shared places, with invented residents
# and centres, so a run reads them without fetching.
KENT_RESIDENTS = (
    (DARTFORD, "Dartford", 117000),
    (GRAVESHAM, "Gravesham", 107000),
    ("E06000035", "Medway", 280000),
)
KENT_CENTRES = (
    (DARTFORD, 51.44, 0.21),
    (GRAVESHAM, 51.43, 0.37),
    ("E06000035", 51.40, 0.55),
)


def _table(noted: tuple[str, ...] = ()) -> bytes:
    """Offences for every partnership the lookup lists, as ONS lays them out.

    The partnerships in ``noted`` are marked, as ONS marks those it says are
    incomplete.
    """
    names = {
        part.area_code: part.area_name
        for part in local_authority_lookup("community_safety_partnership")
    }
    rows = [
        [
            "E23000000",
            "Kent [note 5]" if code in noted else "A force",
            code,
            name,
            "",
            name,
            *OFFENCES.get(code, (100.0, 40.0)),
        ]
        for code, name in sorted(names.items())
    ]
    notes = [
        ["Note number", "Note text"],
        [5.0, "Crime data for these are recorded under an unassigned CSP group."],
    ]
    return ods({"Notes - CSP": notes, "Table C2": [["Table C2"], HEADER, *rows]})


def _serve(monkeypatch: pytest.MonkeyPatch, noted: tuple[str, ...] = ()) -> MagicMock:
    """Serve ONS's tables, with some partnerships marked as incomplete."""
    return serve_gov_uk(monkeypatch, PAGES, {FILE: _table(noted)})


@pytest.fixture(autouse=True)
def ons(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Serve ONS's tables, and keep the residents and centres the runs need."""
    answer = _serve(monkeypatch)
    keep_places(KENT_RESIDENTS, KENT_CENTRES)
    return answer


def _compared(result: AnalysisResult) -> dict[str, int]:
    """The offences counted in each local authority compared, by its code."""
    table = result.table("by_local_authority")
    return {row["geography_code"]: row["people_in_need"] for row in table.rows}


@pytest.mark.parametrize("need", NEEDS)
@pytest.mark.parametrize(("analysis_id", "rows", "options"), RUNS)
def test_each_need_analysis_takes_the_crime_measures(
    analysis_id: str, rows: list[dict], options: dict, need: str
) -> None:
    result = run_analysis(analysis_id, rows, options={"need": need, **options})

    crime = next(s for s in result.sources if s.id == "ons-police-recorded-crime")
    assert crime.edition == "year ending June 2026"
    assert area(result) == "England and Wales"
    assert result.figure("people_in_need").unit == "offences"


def test_partnership_offences_are_shared_out_to_councils() -> None:
    rows = [
        {"local_authority": "Dartford", "count": 30},
        {"local_authority": "Gravesham", "count": 20},
        *COUNCIL_COUNTS,
    ]

    result = run_analysis(
        "need-reach",
        rows,
        options={
            "need": NEEDS[0],
            "catchment": ["Lewisham", "Dartford", "Gravesham"],
        },
    )

    # Lewisham is a partnership of its own. Dartford and Gravesham share one:
    # 52.2% and 47.8% of its residents at the 2021 Census.
    assert _compared(result) == {
        "E09000023": 3000,
        DARTFORD: 522,
        GRAVESHAM: 478,
    }


def test_partnerships_ons_marks_as_incomplete_are_left_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(monkeypatch, KENT_NOTED)
    named = (
        "ONS has no figures for year ending June 2026 for 5 community safety "
        "partnerships: Dartford and Gravesham; Maidstone; Medway; Tonbridge and "
        "Malling; Tunbridge Wells. So these local authorities are left out of "
        "the comparison: Dartford; Gravesham; Maidstone; Medway; Tonbridge and "
        "Malling; Tunbridge Wells."
    )

    result = run_analysis(
        "need-reach",
        COUNCIL_COUNTS,
        options={"need": NEEDS[1], "catchment": ["Lewisham", "Greenwich"]},
    )
    with pytest.raises(AnalysisInputError) as caught:
        run_analysis(
            "need-reach",
            [*COUNCIL_COUNTS, {"local_authority": "Medway", "count": 10}],
            options={"need": NEEDS[1], "catchment": ["Medway"]},
        )

    assert named in result.warnings
    assert str(caught.value).startswith(named)


def test_a_result_counts_offences_not_people() -> None:
    result = run_analysis(
        "need-reach",
        COUNCIL_COUNTS,
        options={"need": NEEDS[0], "catchment": ["Lewisham", "Greenwich"]},
    )

    counted = result.figure("people_in_need")
    assert counted.label == (
        "Offences recorded in the area you serve (Crimes recorded by the "
        "police, excluding fraud)"
    )
    # Lewisham's 3,000 and Greenwich's 2,500.
    assert counted.value == 5500
    assert result.table("by_local_authority").headings["people_in_need"] == (
        "Offences recorded"
    )
    assert any("not people or victims" in caveat for caveat in result.caveats)
    # Offences are in places; they do not live there. Your people do.
    assert "offences recorded live" not in result.answer
    assert "of your people live there." in result.answer
    assert result.figure("share_of_need_in_high_need_areas").label == (
        "Share of offences recorded that are in high-need local authorities"
    )
    cited = [source.id for source in result.sources]
    assert "ons-police-recorded-crime" in cited
    assert "ons-local-authority-lookups" in cited
    assert "in whole offences" in json.dumps(result.to_dict())


def test_keeping_both_needs_fetches_the_file_once(ons: MagicMock) -> None:
    """Both needs come from one file, so keeping them fetches it once (#241)."""
    kept = download_datasets("ons-police-recorded-crime")

    assert [path.name for path in kept["ons-police-recorded-crime"]] == [
        "recorded_crime.json",
        "violence_against_the_person.json",
    ]
    assert [call.args[0] for call in ons.call_args_list] == [
        "https://www.ons.gov.uk/peoplepopulationandcommunity/crimeandjustice/"
        "datasets/policeforceareadatatables/data",
        f"https://www.ons.gov.uk{EDITION}/data",
        FILE,
    ]
