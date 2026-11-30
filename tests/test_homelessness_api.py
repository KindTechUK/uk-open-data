"""Tests for the MHCLG statutory homelessness loader."""

from collections.abc import Iterator
from typing import Any
from unittest import mock

import narwhals as nw
import pytest
from spreadsheets import ods

from uk_open_data.homelessness import api, clear_cache, load_homelessness

ASSETS = "https://assets.publishing.service.gov.uk/media"
LATEST = f"{ASSETS}/b/Detailed_LA_202606_revised.ods"
# The page's files, out of order as gov.uk lists them. The latest quarter is
# there as first published, revised, and in a zip.
ATTACHMENTS = [
    {
        "title": "Detailed local authority level tables: January to March 2026 "
        "(revised)",
        "url": f"{ASSETS}/a/Detailed_LA_202603_revised.ods",
    },
    {
        "title": "Detailed local authority level tables: April to June 2026",
        "url": f"{ASSETS}/f/Detailed_LA_202606.ods",
    },
    {
        "title": "Detailed local authority level tables: April to June 2026 (revised)",
        "url": LATEST,
    },
    {
        "title": "Detailed local authority level tables: April to June 2026",
        "url": f"{ASSETS}/g/Detailed_LA_202606.zip",
    },
    {
        "title": "Detailed local authority level tables: July to September 2025 "
        "(revised) - Accessible",
        "url": f"{ASSETS}/c/Detailed_LA_202509_accessible.ods",
    },
    {
        "title": "Detailed local authority level tables: financial year 2024-25",
        "url": f"{ASSETS}/d/Detailed_LA_2024-25.ods",
    },
    {
        "title": "Statutory homelessness England level time series live tables",
        "url": f"{ASSETS}/e/England_202606.ods",
    },
]
TITLE = [
    ["Table A1 - Number of households, April to June 2026, England [note 1]"],
    ["Return to contents"],
    ["Some shorthand is used in this table, [z] = not applicable."],
]
A1_HEADER = [
    "Organisation Identification Code",
    "Area Name",
    "Initial assessments  \n\nTotal\n\n[note 2]",
    "Assessed as owed a duty \n\nOwed a prevention or relief duty\n\nTotal",
]
TA1_HEADER = [
    "Organisation Identification Code",
    "Area Name",
    "Households in TA \n\nTotal\n\n[note 34]",
    "Households in area \n\n(thousands)\n\n[note 5]",
]
# England, a region and invented counts for four councils as MHCLG lays them out.
A1 = [
    ["E92000001", "ENGLAND", 89260.0, 80600.0],
    ["E12000007", "London", 18160.0, 15940.0],
    ["[z]", "Rest of England", 71100.0, 64660.0],
    ["E07000066", "Basildon", "[x]", "[x]"],
    ["E08000003", "Manchester", 1520.0, 1410.0],
    ["E09000023", "Lewisham", 700.0, 655.0],
    ["E06000014", "York", 234.0, 234.0],
]
TA1 = [
    ["E92000001", "ENGLAND", 131140.0, 24636.976],
    ["E07000066", "Basildon", "[x]", 77.943],
    ["E08000003", "Manchester", 3050.0, 236.1],
    ["E09000023", "Lewisham", 2900.0, 120.4],
    ["E06000014", "York", "[c]", 92.2],
]


def _workbook(
    a1_header: list[Any] = A1_HEADER, a1: list[list[Any]] = A1, ta1: bool = True
) -> bytes:
    """A quarter's file with its two tables, each under a title of a few lines."""
    sheets = {"Contents": [["Table of contents"]], "A1": [*TITLE, a1_header, *a1]}
    if ta1:
        sheets["TA1"] = [*TITLE[:2], TA1_HEADER, *TA1]
    return ods(sheets)


def _serve(
    monkeypatch: pytest.MonkeyPatch,
    workbook: bytes,
    attachments: list[dict[str, str]] = ATTACHMENTS,
) -> mock.MagicMock:
    """Answer for the page through the content API, and for its files."""

    def get(url: str, **kwargs: Any) -> mock.MagicMock:
        if url == api.CONTENT_API_URL:
            page = {"details": {"attachments": attachments}}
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


def test_the_latest_quarter_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    get = _serve(monkeypatch, _workbook())

    councils = nw.from_native(load_homelessness(), eager_only=True)

    assert [call.args[0] for call in get.call_args_list] == [
        "https://www.gov.uk/api/content/government/statistical-data-sets/"
        "live-tables-on-homelessness",
        LATEST,
    ]
    assert councils.columns == [
        "geography_code",
        "geography_name",
        "quarter",
        "households_owed_a_duty",
        "households_in_temporary_accommodation",
    ]
    rows = {row[0]: row for row in councils.rows()}
    assert set(rows) == {"E07000066", "E08000003", "E09000023", "E06000014"}
    assert rows["E08000003"] == (
        "E08000003",
        "Manchester",
        "April to June 2026",
        1410.0,
        3050.0,
    )
    assert rows["E09000023"][3:] == (655.0, 2900.0)


def test_a_council_with_no_return_has_no_figure_not_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(monkeypatch, _workbook())

    councils = nw.from_native(load_homelessness(), eager_only=True)

    missing = councils.select(
        "geography_code",
        nw.col("households_owed_a_duty").is_null(),
        nw.col("households_in_temporary_accommodation").is_null(),
    )
    rows = {code: (owed, housed) for code, owed, housed in missing.rows()}
    assert rows["E07000066"] == (True, True)
    assert rows["E06000014"] == (False, True)
    york = councils.filter(nw.col("geography_code") == "E06000014")
    assert york["households_owed_a_duty"].to_list() == [234.0]


@pytest.mark.parametrize(
    ("workbook", "attachments"),
    [
        pytest.param(_workbook(), ATTACHMENTS[3:], id="no quarter's file"),
        pytest.param(
            _workbook(["Code", *A1_HEADER[1:]]), ATTACHMENTS, id="no header row"
        ),
        pytest.param(
            _workbook([*A1_HEADER[:3], "Owed a duty"]), ATTACHMENTS, id="renamed"
        ),
        pytest.param(_workbook(ta1=False), ATTACHMENTS, id="no table TA1"),
        pytest.param(
            _workbook(a1=[[f"Area {row[0]}", *row[1:]] for row in A1]),
            ATTACHMENTS,
            id="codes moved",
        ),
    ],
)
def test_a_changed_layout_says_which_source_changed(
    monkeypatch: pytest.MonkeyPatch,
    workbook: bytes,
    attachments: list[dict[str, str]],
) -> None:
    _serve(monkeypatch, workbook, attachments)

    with pytest.raises(ValueError, match="MHCLG's statutory homelessness tables"):
        load_homelessness()
