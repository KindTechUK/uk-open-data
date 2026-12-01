"""DESNZ's households in fuel poverty as the need the analyses compare places by."""

from unittest import mock

import pytest
import requests
from need_fakes import COUNCIL_COUNTS, RUNS, keep_places, serve_gov_uk
from spreadsheets import ods

from uk_open_data.analyses import AnalysisInputError, run_analysis
from uk_open_data.fuel_poverty import api

TABLES_FILE = "https://assets.publishing.service.gov.uk/media/b/fuel-poverty.xlsx"
PAGE = {
    "title": "Sub-regional fuel poverty data 2026 (2024 data)",
    "details": {
        "attachments": [
            {
                "title": "Sub-regional fuel poverty, 2024 data (Excel)",
                "url": TABLES_FILE,
            }
        ]
    },
}
# DESNZ's figures for 2024, with the shares rounded: England, two regions, three
# counties and six councils. Households in fuel poverty is the sixth column.
TABLE_2 = [
    ["Table 2: Fuel Poverty in England by Local Authority, 2024"],
    [None],
    [
        "Local Authority code [Note 4]",
        "Nation or Region",
        "County or Unitary Authority",
        "Local Authority District",
        "Number of households",
        "Number of households in fuel poverty",
        "Proportion of households fuel poor (%)",
    ],
    ["E92000001", "ENGLAND", "", "", 24845794.0, 2472012.0, 9.9],
    ["E12000002", "NORTH WEST ", "", "", 3295290.0, 336746.0, 10.2],
    [
        "E11000001",
        "NORTH WEST ",
        "Greater Manchester (Met County)",
        "",
        1231047.0,
        126288.0,
        10.3,
    ],
    [
        "E08000003",
        "NORTH WEST ",
        "Greater Manchester (Met County)",
        "Manchester",
        224104.0,
        26843.0,
        12.0,
    ],
    ["E06000014", "YORKSHIRE AND THE HUMBER", "York", "", 89832.0, 8816.0, 9.8],
    [
        "E08000039",
        "YORKSHIRE AND THE HUMBER",
        "South Yorkshire (Met County)",
        "Sheffield",
        244065.0,
        26450.0,
        10.8,
    ],
    ["E07000066", "EAST OF ENGLAND", "Essex", "Basildon", 80203.0, 5639.0, 7.0],
    ["E12000007", "LONDON", "", "", 3731959.0, 359488.0, 9.6],
    ["E13000001", "LONDON", "Inner London", "", 1537304.0, 144896.0, 9.4],
    ["E09000023", "LONDON", "Inner London", "Lewisham ", 133314.0, 13083.0, 9.8],
    ["E13000002", "LONDON", "Outer London", "", 2194655.0, 214592.0, 9.8],
    ["E09000011", "LONDON", "Outer London", "Greenwich", 124467.0, 11401.0, 9.2],
    ["Back to contents"],
]
NEED = "households_in_fuel_poverty"


@pytest.fixture(autouse=True)
def gov_uk(monkeypatch: pytest.MonkeyPatch) -> mock.MagicMock:
    """Serve DESNZ's tables, and keep the residents and centres the runs need."""
    workbook = ods({"Contents": [["Table of Contents"]], "Table 2": TABLE_2})
    answer = serve_gov_uk(
        monkeypatch, {api.CONTENT_API_URL: PAGE}, {TABLES_FILE: workbook}
    )
    keep_places()
    return answer


@pytest.mark.parametrize(("analysis_id", "rows", "options"), RUNS)
def test_each_need_analysis_takes_fuel_poverty(
    analysis_id: str, rows: list[dict], options: dict
) -> None:
    result = run_analysis(analysis_id, rows, options={"need": NEED, **options})

    cited = next(s for s in result.sources if s.id == "desnz-fuel-poverty")
    assert cited.edition == "2024 data. Official Statistics in Development"
    area = next(c.value for c in result.choices if c.id == "catchment")
    assert area == "England"
    counted = next(f for f in result.figures if f.id == "people_in_need")
    assert counted.unit == "households"
    assert counted.label.startswith("Households")


def test_a_result_counts_households() -> None:
    result = run_analysis(
        "need-reach",
        COUNCIL_COUNTS,
        options={"need": NEED, "catchment": ["Lewisham", "Greenwich"]},
    )

    counted = result.figure("people_in_need")
    assert (counted.value, counted.unit) == (24484, "households")
    loaded = next(s for s in result.working if s.title == "Loaded the need figures")
    assert loaded.detail.startswith(
        "Households in fuel poverty: 92,232 households in need in 6 local "
        "authorities in England."
    )
    caveat = result.caveats[-1]
    assert caveat.startswith("The figures count households, not people")
    assert "modelled estimates" in caveat
    assert "Official Statistics in Development" in caveat


def test_a_source_that_has_moved_gives_the_measures_advice(
    gov_uk: mock.MagicMock,
) -> None:
    moved = requests.Response()
    moved.status_code = 404
    gov_uk.side_effect = lambda url, **kwargs: moved

    with pytest.raises(AnalysisInputError) as raised:
        run_analysis("need-reach", COUNCIL_COUNTS, options={"need": NEED})

    assert raised.value.option == "need"
    assert str(raised.value) == (
        "The need figures could not be loaded from DESNZ. DESNZ's tables may "
        "have moved or changed. The edition read is at "
        "https://www.gov.uk/government/statistics/"
        "sub-regional-fuel-poverty-data-2026-2024-data."
    )
