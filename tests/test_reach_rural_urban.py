"""Reach against rural and urban neighbourhoods, on invented classes.

The fourteen neighbourhoods, their residents and their classes are in
``connector_fakes``. Lewisham's four are one each of urban nearer to a major
town or city (1,500 residents), urban further from one (1,700), larger rural
nearer (1,800) and smaller rural further (2,000). Bristol is urban only.
"""

import json
from typing import Any

import connector_fakes as fakes
import pandas as pd
import pytest
from working_checks import check_working

from uk_open_data._kept import kept_file, table_columns, write_kept
from uk_open_data.analyses import (
    AnalysisInputError,
    AnalysisResult,
    _deprivation,
    reach_rural_urban,
    run_analysis,
)
from uk_open_data.rural_urban import api as rural_urban_api

pytestmark = pytest.mark.usefixtures("england", "rural_urban")

# People in Lewisham's four neighbourhoods: 80 in its urban two, 20 in its
# rural two.
LEWISHAM = [
    {"lsoa_code": "E01000001", "count": 48},
    {"lsoa_code": "E01000002", "count": 32},
    {"lsoa_code": "E01000003", "count": 12},
    {"lsoa_code": "E01000004", "count": 8},
]
CLASS_NAMES = [
    "Urban: Nearer to a major town or city",
    "Urban: Further from a major town or city",
    "Larger rural: Nearer to a major town or city",
    "Larger rural: Further from a major town or city",
    "Smaller rural: Nearer to a major town or city",
    "Smaller rural: Further from a major town or city",
]


def _run(rows: list[dict], **options: Any) -> AnalysisResult:
    """Run the analysis on neighbourhood counts, or on postcodes."""
    return run_analysis("reach-rural-urban", rows, options=options)


def _value(result: AnalysisResult, figure_id: str) -> Any:
    """A figure's value."""
    return result.figure(figure_id).value


def _source_ids(result: AnalysisResult) -> list[str]:
    """The ids of the sources a result cites."""
    return [source.id for source in result.sources]


def _people(result: AnalysisResult) -> list[int | None]:
    """The people in each class, as the table by class shows them."""
    return [row["people"] for row in result.table("by_class").rows]


def test_counts_in_one_council_are_compared_with_its_residents() -> None:
    result = _run(LEWISHAM)

    # Lewisham's residents: 3,800 in its rural two, of 7,000.
    assert _value(result, "share_rural") == 20.0
    assert _value(result, "catchment_share_rural") == 54.3
    assert _value(result, "reach_per_1000_rural") == 5.26
    assert _value(result, "reach_per_1000_elsewhere") == 25.0
    assert result.key_figures == (
        "share_rural",
        "catchment_share_rural",
        "reach_per_1000_rural",
    )
    assert result.table("by_class").rows == [
        {
            "rural_urban_class": "Urban: Nearer to a major town or city",
            "people": 48,
            "share_of_people": 48.0,
            "residents": 1500,
            "share_of_residents": 21.4,
            "people_per_1000": 32.0,
            "suppressed": False,
        },
        {
            "rural_urban_class": "Urban: Further from a major town or city",
            "people": 32,
            "share_of_people": 32.0,
            "residents": 1700,
            "share_of_residents": 24.3,
            "people_per_1000": 18.82,
            "suppressed": False,
        },
        {
            "rural_urban_class": "Larger rural: Nearer to a major town or city",
            "people": 12,
            "share_of_people": 12.0,
            "residents": 1800,
            "share_of_residents": 25.7,
            "people_per_1000": 6.67,
            "suppressed": False,
        },
        {
            "rural_urban_class": "Larger rural: Further from a major town or city",
            "people": 0,
            "share_of_people": 0.0,
            "residents": 0,
            "share_of_residents": 0.0,
            "people_per_1000": None,
            "suppressed": False,
        },
        {
            "rural_urban_class": "Smaller rural: Nearer to a major town or city",
            "people": 0,
            "share_of_people": 0.0,
            "residents": 0,
            "share_of_residents": 0.0,
            "people_per_1000": None,
            "suppressed": False,
        },
        {
            "rural_urban_class": "Smaller rural: Further from a major town or city",
            "people": 8,
            "share_of_people": 8.0,
            "residents": 2000,
            "share_of_residents": 28.6,
            "people_per_1000": 4.0,
            "suppressed": False,
        },
    ]
    assert result.answer == (
        "Of your people in the area you serve, 20.0% live in rural "
        "neighbourhoods. Of everyone who lives in that area, 54.3% do, so you "
        "reach those neighbourhoods less than their share."
    )
    assert _source_ids(result) == ["ons-rural-urban-2021", "iod-2025"]
    check_working(result)


def test_england_and_wales_are_compared_together() -> None:
    rows = [
        {"lsoa_code": "E01000001", "count": 30},
        {"lsoa_code": "W01000241", "count": 20},
    ]

    result = _run(rows, catchment="England and Wales")

    # Of the 23,957 residents of the fourteen, 7,902 live in the five rural
    # ones: two in Lewisham, and one each in Newcastle-under-Lyme, County
    # Durham and Denbighshire.
    assert _value(result, "share_rural") == 40.0
    assert _value(result, "catchment_share_rural") == 33.0
    assert [row["residents"] for row in result.table("by_class").rows] == [
        10510,
        5545,
        1800,
        1300,
        2802,
        2000,
    ]
    assert result.answer == (
        "Of your people in England and Wales, 40.0% live in rural "
        "neighbourhoods. Of everyone who lives in England and Wales, 33.0% do, "
        "so you reach those neighbourhoods more than their share."
    )
    assert set(_source_ids(result)) == {
        "ons-rural-urban-2021",
        "iod-2025",
        "wimd-2025",
        "nomis-nm_2014_1",
    }


def test_an_area_with_no_rural_neighbourhood_says_so() -> None:
    rows = [
        {"lsoa_code": "E01000008", "count": 20},
        {"lsoa_code": "E01000009", "count": 10},
    ]

    result = _run(rows)

    assert _value(result, "share_rural") == 0.0
    assert _value(result, "catchment_share_rural") == 0.0
    assert _value(result, "reach_per_1000_rural") is None
    assert result.answer == (
        "No neighbourhood in the area you serve is among those ONS classes as "
        "rural, so none of your people there live in one."
    )


def test_a_few_rural_residents_of_a_large_area_are_not_called_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Lewisham's two urban neighbourhoods hold 4,000,000 people, its rural two
    # 1,500: 0.0375% of them, which the share shown rounds to 0.0%.
    residents = {
        "E01000001": 2_000_000.0,
        "E01000002": 2_000_000.0,
        "E01000003": 1_000.0,
        "E01000004": 500.0,
    }

    def load_imd(nation: str = "UK", year: int | None = None) -> pd.DataFrame:
        frame = fakes.load_imd(nation, year)
        frame["population"] = [
            residents.get(code, population)
            for code, population in zip(
                frame["geography_code"], frame["population"], strict=True
            )
        ]
        return frame

    monkeypatch.setattr(_deprivation, "load_imd", load_imd)

    result = _run(LEWISHAM)

    assert _value(result, "catchment_share_rural") == 0.0
    assert result.answer == (
        "Of your people in the area you serve, 20.0% live in rural "
        "neighbourhoods. Of everyone who lives in that area, 0.0% do, so you "
        "reach those neighbourhoods more than their share."
    )


def test_every_column_has_a_plain_heading() -> None:
    result = _run(LEWISHAM)

    assert result.table("by_class").headings["rural_urban_class"] == (
        "Rural-urban class"
    )
    assert not [
        column
        for table in result.tables
        for column in table.columns
        if table.headings[column] == column
    ]


def test_people_in_an_unclassed_neighbourhood_are_left_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    classes = tuple(row for row in fakes.RURAL_URBAN if row[0] != "E01000003")
    monkeypatch.setattr(
        reach_rural_urban,
        "load_rural_urban",
        lambda: fakes.rural_urban_frame(classes),
    )

    result = _run(LEWISHAM)

    assert _value(result, "people_located") == 88
    assert _value(result, "share_rural") == 9.1
    assert (
        "12 people were placed outside England and Wales, or in a neighbourhood "
        "with no rural-urban class (for example a 2011 code). They are left out."
    ) in result.warnings


def test_scotland_is_not_covered() -> None:
    with pytest.raises(AnalysisInputError) as caught:
        _run(LEWISHAM, catchment="Scotland")

    assert caught.value.option == "catchment"
    assert str(caught.value) == (
        "The rural-urban classes do not cover Scotland. Name an area in England "
        "or Wales."
    )


def test_small_counts_are_hidden() -> None:
    rows = [
        {"lsoa_code": "E01000001", "count": 2},
        {"lsoa_code": "E01000003", "count": 20},
        {"lsoa_code": "E01000004", "count": 10},
    ]

    result = _run(rows)

    # The 2 in the urban nearer class, and the smallest other count with it,
    # so neither can be worked out from the total. That one is rural, so the
    # rural share would give the urban 2 away, and is hidden too.
    assert _people(result) == [None, 0, 20, 0, 0, None]
    assert result.figure("share_rural").suppressed
    assert result.figure("reach_per_1000_rural").suppressed
    assert "The share of your people who do is hidden" in result.answer


def test_a_small_rural_count_is_hidden_with_another_rural_one() -> None:
    rows = [
        {"lsoa_code": "E01000001", "count": 30},
        {"lsoa_code": "E01000002", "count": 10},
        {"lsoa_code": "E01000003", "count": 2},
        {"lsoa_code": "E01000004", "count": 20},
    ]

    result = _run(rows)

    # Both hidden counts are rural, so the rural share gives neither away.
    assert _people(result) == [30, 10, None, 0, 0, None]
    assert _value(result, "share_rural") == 35.5


@pytest.mark.parametrize(
    ("rows", "options", "authorities"),
    [
        # Unhidden, Denbighshire's 12 less its 10 smaller rural, a class no
        # other council has, would give away the 2 in its urban neighbourhood.
        pytest.param(
            [
                {"lsoa_code": "E01000005", "count": 20},
                {"lsoa_code": "W01000240", "count": 2},
                {"lsoa_code": "W01000241", "count": 10},
            ],
            {},
            [("Denbighshire", None), ("Newcastle upon Tyne", None)],
            id="a class is hidden",
        ),
        # Every class is shown. Unhidden, County Durham would be its 10 smaller
        # rural, and the 25 urban less Bristol's 22 would give away the 3 in
        # Newcastle upon Tyne, which is urban only.
        pytest.param(
            [
                {"lsoa_code": "E01000005", "count": 3},
                {"lsoa_code": "E01000008", "count": 22},
                {"lsoa_code": "E01000010", "count": 10},
            ],
            {"catchment": ["Newcastle upon Tyne", "Bristol", "County Durham"]},
            [
                ("Bristol, City of", None),
                ("County Durham", None),
                ("Newcastle upon Tyne", None),
            ],
            id="a local authority is hidden",
        ),
        pytest.param(
            [
                {"lsoa_code": "E01000001", "count": 30},
                {"lsoa_code": "W01000241", "count": 20},
            ],
            {"catchment": "England and Wales"},
            [("Lewisham", 30), ("Denbighshire", 20)],
            id="nothing is hidden",
        ),
    ],
)
def test_local_authorities_are_hidden_when_they_would_give_a_count_away(
    rows: list[dict], options: dict[str, Any], authorities: list[tuple]
) -> None:
    result = _run(rows, **options)

    assert [
        (row["lad_name"], row["people"])
        for row in result.table("by_local_authority").rows
    ] == authorities
    hid = "Hid the people in each local authority of the area you serve"
    assert (hid in [step.title for step in result.working]) == (
        authorities[0][1] is None
    )
    check_working(result)


def test_hidden_local_authorities_are_not_listed_in_order_of_their_counts() -> None:
    # In order of count, the three hidden counts, which add up to the 5 people
    # shown, would be 3, 1 and 1 or 2, 2 and 1: the last council would be 1.
    rows = [
        {"lsoa_code": "E01000005", "count": 3},
        {"lsoa_code": "E01000008", "count": 1},
        {"lsoa_code": "E01000010", "count": 1},
    ]

    result = _run(rows)

    by_name = ["Bristol, City of", "County Durham", "Newcastle upon Tyne"]
    authorities = result.table("by_local_authority").rows
    assert [row["lad_name"] for row in authorities] == by_name
    assert all(row["suppressed"] for row in authorities)
    assert next(c for c in result.choices if c.id == "catchment").value == by_name
    area = next(s for s in result.working if s.title == "Set the area you serve")
    assert area.detail.startswith(f"Area: {', '.join(by_name)}.")


def test_the_map_shades_neighbourhoods_by_class() -> None:
    result = _run(LEWISHAM)

    assert result.map is not None
    layer = result.map.layers[0]
    assert (layer.id, layer.value_column, layer.kind) == (
        "rural_urban",
        "rural_urban_class",
        "ordinal",
    )
    assert list(layer.categories) == CLASS_NAMES
    assert {
        row["geography_code"]: row["rural_urban_class"]
        for row in result.table("by_neighbourhood").rows
    } == {
        "E01000001": "Urban: Nearer to a major town or city",
        "E01000002": "Urban: Further from a major town or city",
        "E01000003": "Larger rural: Nearer to a major town or city",
        "E01000004": "Smaller rural: Further from a major town or city",
    }


def test_a_whole_nation_has_no_map() -> None:
    result = _run(LEWISHAM, catchment="England")

    assert result.map is None
    assert (
        "No map was made because the area you serve is the whole of England. "
        "Name local authorities in 'Area you serve' to get one."
    ) in result.warnings


@pytest.mark.usefixtures("postcode_table")
def test_result_never_holds_a_postcode() -> None:
    rows = [{"postcode": fakes.SECRET_POSTCODE}] * 12

    result = _run(rows)

    dumped = json.dumps(result.to_dict())
    assert fakes.SECRET_POSTCODE not in dumped
    assert fakes.SECRET_POSTCODE.replace(" ", "") not in dumped
    assert _value(result, "people_located") == 12
    check_working(result)


def _read_kept_classes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Read the classes as the package does, from a copy kept on this machine."""
    monkeypatch.setattr(
        reach_rural_urban, "load_rural_urban", rural_urban_api.load_rural_urban
    )


def test_classes_kept_on_this_machine_are_cited_as_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _read_kept_classes(monkeypatch)
    write_kept(
        rural_urban_api.RURAL_URBAN_FOLDER,
        rural_urban_api.KEPT_NAME,
        rural_urban_api.RURAL_URBAN_FILE_FORMAT,
        "invented for a test.",
        {"columns": table_columns(fakes.rural_urban_frame())},
    )

    result = _run(LEWISHAM)

    classes = next(s for s in result.sources if s.id == "ons-rural-urban-2021")
    assert classes.edition.endswith("A copy kept on this machine, invented for a test.")
    assert "Read the rural-urban classes kept on this machine" in [
        step.title for step in result.working
    ]


def _kept_columns(**changed: list[Any]) -> str:
    """A kept copy of the invented classes, with some columns changed."""
    columns = {**table_columns(fakes.rural_urban_frame()), **changed}
    return json.dumps(
        {
            "format": rural_urban_api.RURAL_URBAN_FILE_FORMAT,
            "note": "invented for a test.",
            "columns": {name: v for name, v in columns.items() if v is not None},
        }
    )


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("{not json", id="not JSON"),
        pytest.param(
            _kept_columns(ruc_code=["XX1"] * len(fakes.RURAL_URBAN)),
            id="a class ONS does not have",
        ),
        pytest.param(
            _kept_columns(ruc_code=[["UN1"]] * len(fakes.RURAL_URBAN)),
            id="a class that is not a code",
        ),
        pytest.param(_kept_columns(geography_code=None), id="no codes"),
        pytest.param(_kept_columns(ruc_code=["UN1"]), id="a short column"),
        pytest.param(
            _kept_columns(geography_code=["E01000001"] * len(fakes.RURAL_URBAN)),
            id="a neighbourhood listed twice",
        ),
    ],
)
def test_classes_kept_on_this_machine_that_cannot_be_read_are_an_input_error(
    monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    _read_kept_classes(monkeypatch)
    path = kept_file(rural_urban_api.RURAL_URBAN_FOLDER, rural_urban_api.KEPT_NAME)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")

    with pytest.raises(AnalysisInputError) as caught:
        _run(LEWISHAM)

    assert str(caught.value) == (
        "The rural-urban classes kept on this machine could not be read. Fetch "
        "them again with uk_open_data.rural_urban.download_rural_urban()."
    )
