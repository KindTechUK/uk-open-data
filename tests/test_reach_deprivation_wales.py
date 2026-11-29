"""Reach against deprivation in Wales, against the Welsh index."""

import connector_fakes as fakes
import pandas as pd
import pytest

from uk_open_data.analyses import reach_deprivation, run_analysis

COLUMNS = {"lsoa_code": "lsoa_code", "count": "count"}
# Invented figures for four real Welsh neighbourhoods in two local authorities:
# code, name, local authority code and name, decile, residents.
WALES = pd.DataFrame(
    [
        ("W01000240", "Rhyl West 2", "W06000004", "Denbighshire", 1, 1745),
        ("W01000241", "Rhyl West 3", "W06000004", "Denbighshire", 2, 1602),
        ("W01001741", "Ely 5", "W06000015", "Cardiff", 8, 2210),
        ("W01001742", "Ely 6", "W06000015", "Cardiff", 10, 1900),
    ],
    columns=[
        "geography_code",
        "geography_name",
        "lad_code",
        "lad_name",
        "imd_decile",
        "population",
    ],
).assign(nation="W")


@pytest.fixture(autouse=True)
def both_indices(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Serve the small England and the small Wales, and note which is asked for."""
    asked: list[str] = []

    def load_imd(nation: str, year: int) -> pd.DataFrame:
        asked.append(nation)
        return WALES.copy() if nation == "Wales" else fakes.england_frame()

    monkeypatch.setattr(reach_deprivation, "load_imd", load_imd)
    return asked


def _counts(**people: int) -> list[dict]:
    return [{"lsoa_code": code, "count": n} for code, n in people.items()]


def test_people_in_wales_are_measured_against_the_welsh_index(both_indices):
    rows = _counts(W01000240=30, W01000241=10, W01001741=20)

    result = run_analysis("reach-deprivation", rows, columns=COLUMNS)

    assert both_indices == ["Wales"]
    assert [source.id for source in result.sources] == [
        "wimd-2025",
        "nomis-nm_2014_1",
    ]
    assert result.figure("people_located").label == (
        "People placed in a Welsh neighbourhood"
    )
    # 40 of 60 people live in deciles 1 and 2.
    assert result.figure("share_most_deprived_20").value == 66.7
    # 3,347 of the 7,457 residents of the two local authorities do.
    assert result.figure("catchment_share_most_deprived_20").value == 44.9
    measure = next(c for c in result.choices if c.id == "deprivation_measure")
    assert measure.value == "Welsh Index of Multiple Deprivation 2025, overall index"
    assert "most deprived neighbourhoods in Wales" in result.answer


def test_a_run_covers_one_nation_and_says_who_was_left_out():
    rows = _counts(E01000001=40, E01000002=30, W01000240=12)

    england = run_analysis("reach-deprivation", rows, columns=COLUMNS)
    wales = run_analysis(
        "reach-deprivation", rows, columns=COLUMNS, options={"catchment": "Wales"}
    )

    assert [source.id for source in england.sources] == ["iod-2025"]
    assert england.figure("people_located").value == 70
    assert any(
        "This result covers England only" in warning
        and "To measure the people placed in Wales against the Welsh index, set "
        "'Area you serve' to 'Wales'."
        in warning
        for warning in england.warnings
    )
    assert [source.id for source in wales.sources] == ["wimd-2025", "nomis-nm_2014_1"]
    assert wales.figure("people_located").value == 12
    assert any(
        "To measure the people placed in England against the English index, set "
        "'Area you serve' to 'England'." in warning
        for warning in wales.warnings
    )
