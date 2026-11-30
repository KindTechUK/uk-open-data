"""Tests for the DESNZ sub-regional fuel poverty loader."""

from collections.abc import Iterator
from typing import Any
from unittest import mock

import narwhals as nw
import pytest
from spreadsheets import ods

from uk_open_data.fuel_poverty import api, clear_cache, load_fuel_poverty

ASSETS = "https://assets.publishing.service.gov.uk/media"
XLSX = f"{ASSETS}/b/fuel-poverty-sub-regional-2026-2024-data-tables.xlsx"
# The page's files: the same tables as ODS and as XLSX.
ATTACHMENTS = [
    {
        "title": "Sub-regional fuel poverty, 2024 data (ODS)",
        "url": f"{ASSETS}/a/fuel-poverty-sub-regional-2026-2024-data-tables.ods",
    },
    {"title": "Sub-regional fuel poverty, 2024 data (Excel)", "url": XLSX},
]
TITLE = "Sub-regional fuel poverty data 2026 (2024 data)"
HEADER = [
    "Local Authority code [Note 4]",
    "Nation or Region",
    "County or Unitary Authority",
    "Local Authority District",
    "Number of households",
    "Number of households in fuel poverty",
    "Proportion of households fuel poor (%)",
]
# Rows of DESNZ's Table 2 for 2024, as it lays them out: England, a region,
# counties and the councils in them, then the lines below the table.
ROWS = [
    ["E92000001", "ENGLAND", "", "", 24845794.0, 2472012.0, 9.94941840055504],
    ["E12000001", "NORTH EAST", "", "", 1243107.0, 114144.0, 9.182154070405845],
    [
        "E06000047",
        "NORTH EAST",
        "County Durham",
        "",
        247911.0,
        24731.0,
        9.975757429077369,
    ],
    [
        "E11000003",
        "YORKSHIRE AND THE HUMBER",
        "South Yorkshire (Met County)",
        "",
        617324.0,
        69825.0,
        11.310916147760333,
    ],
    [
        "E08000039",
        "YORKSHIRE AND THE HUMBER",
        "South Yorkshire (Met County)",
        "Sheffield",
        244065.0,
        26450.0,
        10.837276954909553,
    ],
    ["E10000012", "EAST OF ENGLAND", "Essex", "", 658092.0, 55309.0, 8.40444801030859],
    [
        "E07000066",
        "EAST OF ENGLAND",
        "Essex",
        "Basildon",
        80203.0,
        5639.0,
        7.0309090682393425,
    ],
    ["E13000001", "LONDON", "Inner London", "", 1537304.0, 144896.0, 9.42533161951052],
    [
        "E09000023",
        "LONDON",
        "Inner London",
        "Lewisham ",
        133314.0,
        13083.0,
        9.813672982582474,
    ],
    [None, None, None, None, None, None, "England"],
    [None],
    ["Back to contents"],
]


def _workbook(
    header: list[Any] = HEADER, rows: list[list[Any]] = ROWS, sheet: str = "Table 2"
) -> bytes:
    """The release's file, with its table by local authority below a title."""
    title = [
        "Table 2: Fuel Poverty in England by Local Authority [Notes 3 and 4], 2024"
    ]
    return ods(
        {"Contents": [["Table of Contents"]], sheet: [title, [None], header, *rows]}
    )


def _serve(
    monkeypatch: pytest.MonkeyPatch,
    workbook: bytes,
    title: str = TITLE,
    attachments: list[dict[str, str]] = ATTACHMENTS,
) -> mock.MagicMock:
    """Answer for the page through the content API, and for its files."""

    def get(url: str, **kwargs: Any) -> mock.MagicMock:
        if url == api.CONTENT_API_URL:
            page = {"title": title, "details": {"attachments": attachments}}
            return mock.MagicMock(
                status_code=200, json=mock.MagicMock(return_value=page)
            )
        return mock.MagicMock(status_code=200, content=workbook)

    answer = mock.MagicMock(side_effect=get)
    monkeypatch.setattr("uk_open_data._http.requests.get", answer)
    return answer


@pytest.fixture(autouse=True)
def fetched_afresh() -> Iterator[None]:
    """Forget the figures read by another test."""
    clear_cache()
    yield
    clear_cache()


def test_each_council_has_its_households_in_fuel_poverty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    get = _serve(monkeypatch, _workbook())

    councils = nw.from_native(load_fuel_poverty(), eager_only=True)

    assert [call.args[0] for call in get.call_args_list] == [
        "https://www.gov.uk/api/content/government/statistics/"
        "sub-regional-fuel-poverty-data-2026-2024-data",
        XLSX,
    ]
    assert councils.columns == [
        "geography_code",
        "geography_name",
        "year",
        "households",
        "households_in_fuel_poverty",
        "share_in_fuel_poverty",
    ]
    assert sorted(councils.rows()) == [
        ("E06000047", "County Durham", 2024, 247911.0, 24731.0, 9.975757429077369),
        ("E07000066", "Basildon", 2024, 80203.0, 5639.0, 7.0309090682393425),
        ("E08000039", "Sheffield", 2024, 244065.0, 26450.0, 10.837276954909553),
        ("E09000023", "Lewisham", 2024, 133314.0, 13083.0, 9.813672982582474),
    ]


@pytest.mark.parametrize(
    ("workbook", "title", "attachments"),
    [
        pytest.param(
            _workbook(), "Sub-regional fuel poverty", ATTACHMENTS, id="no year"
        ),
        pytest.param(_workbook(), TITLE, ATTACHMENTS[:1], id="no XLSX file"),
        pytest.param(_workbook(sheet="Table 3"), TITLE, ATTACHMENTS, id="no Table 2"),
        pytest.param(
            _workbook(["Code", *HEADER[1:]]), TITLE, ATTACHMENTS, id="no header row"
        ),
        pytest.param(
            _workbook([*HEADER[:5], "Fuel poor households", HEADER[6]]),
            TITLE,
            ATTACHMENTS,
            id="renamed",
        ),
        pytest.param(
            _workbook(rows=[[f"LA {row[0]}", *row[1:]] for row in ROWS]),
            TITLE,
            ATTACHMENTS,
            id="codes moved",
        ),
    ],
)
def test_a_changed_layout_says_which_source_changed(
    monkeypatch: pytest.MonkeyPatch,
    workbook: bytes,
    title: str,
    attachments: list[dict[str, str]],
) -> None:
    _serve(monkeypatch, workbook, title, attachments)

    with pytest.raises(ValueError, match="DESNZ's sub-regional fuel poverty tables"):
        load_fuel_poverty()
