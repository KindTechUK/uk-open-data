"""Tests for the Department for Education statistics API loader."""

import re
from typing import Any
from unittest import mock

import narwhals as nw
import pytest
import requests

from uk_open_data.education import (
    describe_data_set,
    list_data_sets,
    list_publications,
    load_education,
)

API = "https://api.education.gov.uk/statistics/v1"
ABSENCE = "cbbd299f-8297-44bc-92ac-558bcf51f8ad"
PERSISTENT_ABSENCE = "019d209c-08dc-74b6-9edb-52d521406fcf"
# Saved answers from the API, trimmed: two publications, the absence
# publication's two data sets, and one data set cut down to two councils.
PUBLICATIONS = {
    "paging": {"page": 1, "pageSize": 40, "totalResults": 2, "totalPages": 1},
    "results": [
        {
            "id": ABSENCE,
            "title": "Pupil absence in schools in England",
            "slug": "pupil-absence-in-schools-in-england",
            "summary": "Pupil absence, including overall, authorised and "
            "unauthorised absence and persistent absence by reason and pupil "
            "characteristics for the full academic year.",
            "lastPublished": "2026-10-15T08:30:05+00:00",
        },
        {
            "id": "89869bba-0c00-40f7-b7d6-e28cb904ad37",
            "title": "Children in need",
            "slug": "children-in-need",
            "summary": "Statistics on children in need in England, including "
            "child protection plans and referrals to and assessments completed "
            "by children’s social care services.",
            "lastPublished": "2025-10-30T09:30:08+00:00",
        },
    ],
}
DATA_SETS = {
    "paging": {"page": 1, "pageSize": 20, "totalResults": 2, "totalPages": 1},
    "results": [
        {
            "id": PERSISTENT_ABSENCE,
            "title": "Absence for persistent and severe absentees",
            "summary": "Persistent and severe absentee enrolments in full "
            "academic years.",
            "status": "Published",
            "latestVersion": {
                "version": "1.0",
                "published": "2026-03-26T09:30:42.71562+00:00",
                "totalResults": 34701,
                "file": {"id": "46d7be7f-0bf1-4092-a019-97164cba00d1"},
                "timePeriods": {"start": "2006/07", "end": "2024/25"},
                "geographicLevels": ["Local authority", "National", "Regional"],
                "filters": ["Absence type", "School type"],
                "indicators": [
                    "Count of pupil enrolments",
                    "Percentage of pupil enrolments",
                ],
            },
        },
        {
            "id": "019d209b-b031-7497-8205-af255b581d91",
            "title": "Absence sessions by reason",
            "summary": "Reasons for absence sessions in full academic years.",
            "status": "Published",
            "latestVersion": {
                "version": "1.0",
                "published": "2026-03-26T09:30:42.569379+00:00",
                "totalResults": 266041,
                "file": {"id": "a0d20bb7-a919-456c-ae44-83815cc8515a"},
                "timePeriods": {"start": "2006/07", "end": "2024/25"},
                "geographicLevels": ["Local authority", "National", "Regional"],
                "filters": [
                    "Absence reason",
                    "Attendance status",
                    "Attendance type",
                    "School type",
                ],
                "indicators": ["Number of sessions", "Percentage of sessions"],
            },
        },
    ],
}
META = {
    "filters": [
        {
            "id": "daL0Z",
            "column": "absence_type",
            "label": "Absence type",
            "hint": "Filter by persistent or severe absence, or total enrolments",
            "options": [
                {"id": "qYfzj", "label": "Persistent absence"},
                {"id": "BSp07", "label": "Total pupils"},
            ],
        },
        {
            "id": "OS5CL",
            "column": "phase_type_grouping",
            "label": "School type",
            "hint": "Filter by school type",
            "options": [
                {"id": "uWLso", "label": "State-funded secondary"},
                {"id": "X5Vmf", "label": "Total"},
            ],
        },
    ],
    "indicators": [
        {
            "id": "emgou",
            "column": "enrolment_count",
            "label": "Count of pupil enrolments",
            "decimalPlaces": 0,
        },
        {
            "id": "TuAuP",
            "column": "enrolment_percent",
            "label": "Percentage of pupil enrolments",
            "decimalPlaces": 2,
        },
    ],
    "geographicLevels": [
        {"code": "LA", "label": "Local authority"},
        {"code": "NAT", "label": "National"},
        {"code": "REG", "label": "Regional"},
    ],
    "locations": [
        {
            "level": {"code": "LA", "label": "Local authority"},
            "options": [
                {
                    "id": "rQkNj",
                    "label": "Barking and Dagenham",
                    "code": "E09000002",
                    "oldCode": "301",
                },
                {
                    "id": "GCsgr",
                    "label": "Barnet",
                    "code": "E09000003",
                    "oldCode": "302",
                },
            ],
        },
        {
            "level": {"code": "NAT", "label": "National"},
            "options": [{"id": "dP0Zw", "label": "England", "code": "E92000001"}],
        },
        {
            "level": {"code": "REG", "label": "Regional"},
            "options": [{"id": "lZVcB", "label": "London", "code": "E12000007"}],
        },
    ],
    "timePeriods": [
        {"code": "AY", "period": "2023/2024", "label": "2023/24"},
        {"code": "AY", "period": "2024/2025", "label": "2024/25"},
    ],
}


def _result(area: str, absence_type: str, values: dict[str, str]) -> dict[str, Any]:
    """One result of a query, all in ids, as the API gives it, for 2024/25."""
    return {
        "timePeriod": {"code": "AY", "period": "2024/2025"},
        "geographicLevel": "LA",
        "locations": {"LA": area, "NAT": "dP0Zw", "REG": "lZVcB"},
        "filters": {"OS5CL": "X5Vmf", "daL0Z": absence_type},
        "values": values,
    }


# Saved results for all school types: persistent absence and total pupils.
BARKING_PERSISTENT = _result("rQkNj", "qYfzj", {"TuAuP": "17.92429", "emgou": "7226"})
BARKING_TOTAL = _result("rQkNj", "BSp07", {"TuAuP": "z", "emgou": "40314"})
BARNET_PERSISTENT = _result("GCsgr", "qYfzj", {"TuAuP": "15.59658", "emgou": "7992"})
# The symbols DfE's guidance gives for a figure it does not give.
SYMBOLS = ["z", "x", ":", "c", "low", "k", "~", "u"]


def _query(*pages: list[dict[str, Any]]) -> tuple[dict[str, Any], ...]:
    """The answer to a query, page by page, with what the loader reads of it."""
    return tuple(
        {"paging": {"totalPages": len(pages)}, "results": results} for results in pages
    )


QUERY = _query([BARKING_PERSISTENT, BARKING_TOTAL, BARNET_PERSISTENT])


def _serve(
    monkeypatch: pytest.MonkeyPatch, query: tuple[dict[str, Any], ...] = QUERY
) -> mock.MagicMock:
    """Answer each request with the saved answer for its address and page."""
    answers = {
        f"{API}/publications": (PUBLICATIONS,),
        f"{API}/publications/{ABSENCE}/data-sets": (DATA_SETS,),
        # A data set's own summary is the same as its entry in the listing.
        f"{API}/data-sets/{PERSISTENT_ABSENCE}": (DATA_SETS["results"][0],),
        f"{API}/data-sets/{PERSISTENT_ABSENCE}/meta": (META,),
        f"{API}/data-sets/{PERSISTENT_ABSENCE}/query": query,
    }

    def get(url: str, params: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        page = (params or {}).get("page", 1)
        body = answers[url][page - 1]
        return mock.MagicMock(status_code=200, json=mock.MagicMock(return_value=body))

    answer = mock.MagicMock(side_effect=get)
    monkeypatch.setattr("uk_open_data._http.requests.get", answer)
    return answer


def _queries(get: mock.MagicMock) -> list[dict[str, Any]]:
    """The parameters of each query the loader asked for."""
    return [
        call.kwargs["params"]
        for call in get.call_args_list
        if call.args[0].endswith("/query")
    ]


def test_publications_are_listed(monkeypatch: pytest.MonkeyPatch) -> None:
    get = _serve(monkeypatch)

    publications = nw.from_native(list_publications(), eager_only=True)

    assert get.call_args.args[0] == f"{API}/publications"
    assert publications.columns == ["id", "title", "summary", "last_published"]
    assert publications.select("id", "title", "last_published").rows() == [
        (
            "cbbd299f-8297-44bc-92ac-558bcf51f8ad",
            "Pupil absence in schools in England",
            "2026-10-15T08:30:05+00:00",
        ),
        (
            "89869bba-0c00-40f7-b7d6-e28cb904ad37",
            "Children in need",
            "2025-10-30T09:30:08+00:00",
        ),
    ]
    assert publications["summary"].to_list()[1].startswith("Statistics on children")


def test_a_publications_data_sets_are_listed_with_their_levels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    get = _serve(monkeypatch)

    data_sets = nw.from_native(list_data_sets(ABSENCE), eager_only=True)

    assert get.call_args.args[0] == f"{API}/publications/{ABSENCE}/data-sets"
    assert data_sets.columns == [
        "id",
        "title",
        "geographic_levels",
        "first_period",
        "last_period",
        "filters",
        "indicators",
    ]
    assert [list(row) for row in data_sets.rows()] == [
        [
            "019d209c-08dc-74b6-9edb-52d521406fcf",
            "Absence for persistent and severe absentees",
            ["Local authority", "National", "Regional"],
            "2006/07",
            "2024/25",
            ["Absence type", "School type"],
            ["Count of pupil enrolments", "Percentage of pupil enrolments"],
        ],
        [
            "019d209b-b031-7497-8205-af255b581d91",
            "Absence sessions by reason",
            ["Local authority", "National", "Regional"],
            "2006/07",
            "2024/25",
            ["Absence reason", "Attendance status", "Attendance type", "School type"],
            ["Number of sessions", "Percentage of sessions"],
        ],
    ]


def test_a_data_set_loads_with_codes_and_labels_not_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(monkeypatch)

    absence = nw.from_native(load_education(PERSISTENT_ABSENCE), eager_only=True)

    assert absence.columns == [
        "geography_code",
        "geography_name",
        "level",
        "time_period",
        "absence_type",
        "phase_type_grouping",
        "enrolment_count",
        "enrolment_percent",
    ]
    persistent = absence.filter(nw.col("absence_type") == "Persistent absence")
    assert persistent.rows() == [
        (
            "E09000002",
            "Barking and Dagenham",
            "LA",
            "2024/25",
            "Persistent absence",
            "Total",
            7226.0,
            17.92429,
        ),
        (
            "E09000003",
            "Barnet",
            "LA",
            "2024/25",
            "Persistent absence",
            "Total",
            7992.0,
            15.59658,
        ),
    ]
    assert absence["absence_type"].to_list() == [
        "Persistent absence",
        "Total pupils",
        "Persistent absence",
    ]


@pytest.mark.parametrize("symbol", SYMBOLS)
def test_held_back_figures_are_missing_not_zero(
    monkeypatch: pytest.MonkeyPatch, symbol: str
) -> None:
    held_back = _result("GCsgr", "qYfzj", {"TuAuP": symbol, "emgou": symbol})
    _serve(monkeypatch, _query([BARKING_PERSISTENT, held_back]))

    absence = nw.from_native(load_education(PERSISTENT_ABSENCE), eager_only=True)

    missing = absence.select(
        "geography_code",
        nw.col("enrolment_count").is_null(),
        nw.col("enrolment_percent").is_null(),
    )
    assert missing.rows() == [("E09000002", False, False), ("E09000003", True, True)]
    assert absence["enrolment_count"].to_list()[0] == 7226.0


def test_every_page_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    get = _serve(
        monkeypatch, _query([BARKING_PERSISTENT, BARKING_TOTAL], [BARNET_PERSISTENT])
    )

    absence = nw.from_native(load_education(PERSISTENT_ABSENCE), eager_only=True)

    assert [query["page"] for query in _queries(get)] == [1, 2]
    assert absence["geography_code"].to_list() == [
        "E09000002",
        "E09000002",
        "E09000003",
    ]


def test_the_latest_time_period_is_the_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    get = _serve(monkeypatch)

    absence = nw.from_native(load_education(PERSISTENT_ABSENCE), eager_only=True)

    [query] = _queries(get)
    assert query["timePeriods.eq"] == "2024/2025|AY"
    assert query["geographicLevels.eq"] == "LA"
    assert absence["time_period"].unique().to_list() == ["2024/25"]


@pytest.mark.parametrize(
    ("asked", "offered"),
    [
        pytest.param(
            {"level": "LAD"},
            "LA (Local authority), NAT (National), REG (Regional)",
            id="level",
        ),
        pytest.param(
            {"indicators": ["Count of pupil enrolments", "Overall absence rate"]},
            "Count of pupil enrolments (emgou, enrolment_count), "
            "Percentage of pupil enrolments (TuAuP, enrolment_percent)",
            id="indicator",
        ),
    ],
)
def test_an_unknown_level_or_indicator_names_what_is_offered(
    monkeypatch: pytest.MonkeyPatch, asked: dict[str, Any], offered: str
) -> None:
    get = _serve(monkeypatch)

    with pytest.raises(ValueError, match=re.escape(offered)):
        load_education(PERSISTENT_ABSENCE, **asked)
    assert _queries(get) == []


def test_an_unknown_data_set_is_named_not_a_bare_404(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    missing = mock.MagicMock(status_code=404)
    missing.raise_for_status.side_effect = requests.HTTPError("404 Client Error")
    monkeypatch.setattr(
        "uk_open_data._http.requests.get", mock.MagicMock(return_value=missing)
    )

    with pytest.raises(ValueError, match="DfE's data set not-an-id could not be found"):
        load_education("not-an-id")


def test_a_data_set_is_described_with_its_column_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    get = _serve(monkeypatch)

    described = nw.from_native(describe_data_set(PERSISTENT_ABSENCE), eager_only=True)

    assert described.columns == ["kind", "column", "label", "id"]
    assert described.rows() == [
        ("filter", "absence_type", "Absence type", "daL0Z"),
        ("filter", "phase_type_grouping", "School type", "OS5CL"),
        ("indicator", "enrolment_count", "Count of pupil enrolments", "emgou"),
        ("indicator", "enrolment_percent", "Percentage of pupil enrolments", "TuAuP"),
    ]
    meta = [call for call in get.call_args_list if call.args[0].endswith("/meta")]
    assert meta[0].kwargs["params"] == {"dataSetVersion": "1.0"}
