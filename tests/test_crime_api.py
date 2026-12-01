"""Tests for the police recorded crime loader."""

from typing import Any
from unittest import mock

import narwhals as nw
import pytest
from need_fakes import serve_gov_uk
from spreadsheets import ods

from uk_open_data.crime import api, load_crime

EDITION = (
    "/peoplepopulationandcommunity/crimeandjustice/datasets/"
    "policeforceareadatatables/yearendingjune2026"
)
OLDER = (
    "/peoplepopulationandcommunity/crimeandjustice/datasets/"
    "policeforceareadatatables/yearendingmarch2026"
)
DATASET_JSON = f"{api.DATASET_PAGE}/data"
EDITION_JSON = f"https://www.ons.gov.uk{EDITION}/data"
FILE = f"https://www.ons.gov.uk/file?uri={EDITION}/pfatablesyejune2026.xlsx"
TITLE = [
    ["Table C2: Number of police recorded crimes by Community Safety Partnership"],
    ["This worksheet contains one table. [x] indicates data are unavailable."],
    ["Source: Police recorded crime from the Home Office"],
]
HEADER = [
    "Police Force\nArea code",
    "Police Force\nArea name",
    "Community Safety\nPartnership code",
    "Community Safety\nPartnership name",
    "Local Authority code",
    "Local Authority name",
    "Total recorded crime\n (excluding fraud)",
    "Violence against the person",
    "Robbery",
]
# Invented offences, laid out as ONS lays them out: a force's total, its
# partnerships, and the offences it could not place. Medway's row is marked,
# as ONS marks partnerships whose crimes it records as "Unassigned".
FORCE_TOTAL = [
    "E23000001",
    "Metropolitan Police",
    "",
    "",
    "",
    "",
    9000.0,
    3000.0,
    400.0,
]
LEWISHAM = [
    "E23000001",
    "Metropolitan Police",
    "E22000208",
    "Lewisham",
    "E09000023",
    "Lewisham",
    3000.0,
    1000.0,
    150.0,
]
UNASSIGNED = [
    "E23000001",
    "Metropolitan Police",
    "",
    "Unassigned Metropolitan Police",
    "",
    "",
    120.0,
    40.0,
    3.0,
]
CARDIFF = [
    "W15000003",
    "South Wales",
    "W14000015",
    "Cardiff",
    "W06000015",
    "Cardiff",
    3600.0,
    1100.0,
    # A figure revised after release is text with a mark.
    "1,030 [r]",
]
MEDWAY = [
    "E23000032",
    "Kent [note 5]",
    "E22000143",
    "Medway",
    "E06000035",
    "Medway",
    96.0,
    29.0,
    1.0,
]
# A partnership marked with a note about something else keeps its figures.
NEWCASTLE = [
    "E23000007",
    "Northumbria [note 4]",
    "E22000185",
    "Newcastle upon Tyne",
    "E08000021",
    "Newcastle upon Tyne",
    2800.0,
    900.0,
    # A force moved offences out between years: no count.
    -3.0,
]
ROWS = [FORCE_TOTAL, LEWISHAM, UNASSIGNED, CARDIFF, MEDWAY, NEWCASTLE]
# The notes, as ONS words them: note 5 says Medway's offences are recorded as
# "Unassigned".
NOTES = [
    ["CSP notes"],
    ["Note number", "Note text"],
    [1.0, "Caution must be taken when interpreting small numbers of offences."],
    [
        4.0,
        "Northumbria is improving how it records where crimes happen, so more "
        "crime records than usual have an 'unassigned' CSP. Its overall crime "
        "figures remain accurate.",
    ],
    [
        5.0,
        "Due to ongoing IT issues, crime data for Medway are recorded under an "
        "unassigned CSP group from 2024 onwards.",
    ],
]
EDITIONS = [{"uri": EDITION}, {"uri": OLDER}]
DOWNLOADS = [{"file": "pfatablesyejune2026.xlsx"}]


def _workbook(
    header: list[str] = HEADER,
    rows: list[list[Any]] = ROWS,
    sheet: str = "Table C2",
    notes: str = "Notes - CSP",
) -> bytes:
    """The edition's file, with the table of offences by partnership."""
    return ods(
        {notes: NOTES, "Table C1": [["Table C1"]], sheet: [*TITLE, header, *rows]}
    )


def _serve(
    monkeypatch: pytest.MonkeyPatch,
    workbook: bytes,
    editions: list[dict[str, str]] = EDITIONS,
    downloads: list[dict[str, str]] = DOWNLOADS,
) -> mock.MagicMock:
    """Answer as the ONS website does, for the dataset, its edition and the file."""
    pages = {
        DATASET_JSON: {"datasets": editions},
        EDITION_JSON: {
            "description": {"edition": "Year ending June 2026"},
            "downloads": downloads,
        },
    }
    return serve_gov_uk(monkeypatch, pages, {FILE: workbook})


def test_each_partnership_has_its_offences(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, _workbook())

    table = nw.from_native(load_crime(), eager_only=True)

    assert table.columns == [
        "geography_code",
        "geography_name",
        "police_force_area",
        "year",
        "total_recorded_crime",
        "violence_against_the_person",
        "robbery",
    ]
    # The force's total and its unassigned offences are left out.
    rows = {row[0]: row for row in table.rows()}
    assert set(rows) == {"E22000208", "W14000015", "E22000143", "E22000185"}
    assert rows["E22000208"] == (
        "E22000208",
        "Lewisham",
        "Metropolitan Police",
        "year ending June 2026",
        3000.0,
        1000.0,
        150.0,
    )
    assert rows["W14000015"][4:] == (3600.0, 1100.0, 1030.0)
    # A partnership whose offences ONS notes are recorded as "Unassigned" has
    # no figures, not its few.
    medway = table.filter(nw.col("geography_code") == "E22000143")
    assert medway["police_force_area"].to_list() == ["Kent"]
    assert medway["total_recorded_crime"].is_null().to_list() == [True]
    assert medway["violence_against_the_person"].is_null().to_list() == [True]
    # A note about something else, even one about unassigned offences,
    # leaves the figures as they are. A negative count is no count.
    newcastle = table.filter(nw.col("geography_code") == "E22000185")
    assert newcastle["police_force_area"].to_list() == ["Northumbria"]
    assert newcastle["total_recorded_crime"].to_list() == [2800.0]
    assert newcastle["violence_against_the_person"].to_list() == [900.0]
    assert newcastle["robbery"].is_null().to_list() == [True]


def test_the_latest_edition_is_found_from_the_dataset_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    get = _serve(monkeypatch, _workbook())

    load_crime()

    assert [call.args[0] for call in get.call_args_list] == [
        "https://www.ons.gov.uk/peoplepopulationandcommunity/crimeandjustice/"
        "datasets/policeforceareadatatables/data",
        EDITION_JSON,
        FILE,
    ]


@pytest.mark.parametrize(
    ("workbook", "editions", "downloads"),
    [
        pytest.param(_workbook(), [], DOWNLOADS, id="no editions"),
        pytest.param(_workbook(), EDITIONS, [{"file": "tables.csv"}], id="no xlsx"),
        pytest.param(
            _workbook(sheet="Table C3"), EDITIONS, DOWNLOADS, id="no table C2"
        ),
        pytest.param(_workbook(notes="Notes"), EDITIONS, DOWNLOADS, id="no notes"),
        pytest.param(
            _workbook(
                [*HEADER[:7], "Total recorded crime (including fraud)", *HEADER[7:]]
            ),
            EDITIONS,
            DOWNLOADS,
            id="two totals",
        ),
        pytest.param(
            _workbook([*HEADER[:7], "Violence", *HEADER[8:]]),
            EDITIONS,
            DOWNLOADS,
            id="violence renamed",
        ),
        pytest.param(
            _workbook(
                [
                    *HEADER[:2],
                    "Partnership code",
                    *HEADER[3:],
                ]
            ),
            EDITIONS,
            DOWNLOADS,
            id="code renamed",
        ),
        pytest.param(
            _workbook(rows=[FORCE_TOTAL, UNASSIGNED]),
            EDITIONS,
            DOWNLOADS,
            id="no partnerships",
        ),
    ],
)
def test_a_changed_layout_says_which_source_changed(
    monkeypatch: pytest.MonkeyPatch,
    workbook: bytes,
    editions: list[dict[str, str]],
    downloads: list[dict[str, str]],
) -> None:
    _serve(monkeypatch, workbook, editions, downloads)

    with pytest.raises(ValueError, match="ONS's police recorded crime tables"):
        load_crime()
