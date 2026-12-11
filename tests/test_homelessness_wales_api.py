"""The Welsh Government's homelessness figures by council, read from StatsWales.

The table is replaced with a small invented one, so no test uses the network.
"""

from unittest.mock import MagicMock

import narwhals as nw
import pytest
from need_fakes import serve_gov_uk

from uk_open_data import homelessness
from uk_open_data.analyses import clear_caches
from uk_open_data.homelessness import load_homelessness_wales, wales

HEADER = "Data values,Data description,Period,Area,Outcomes,Notes"
PREVENTION = "Eligible, threatened with homelessness, prevention assistance provided"
PREVENTED = f"Successful prevention - {PREVENTION}"
RELIEF = "Eligible, homeless, subject to duty to help to secure"
RELIEVED = f"Successfully relieved - {RELIEF}"
MAIN_DUTY = "Eligible, unintentionally homeless and in priority need"
DISCHARGED = f"Positively discharged - {MAIN_DUTY}"
OUTCOMES = {
    PREVENTION: "66",
    PREVENTED: "66",
    RELIEF: "73",
    RELIEVED: "73",
    MAIN_DUTY: "75",
    DISCHARGED: "75",
}


def _rows(year: str, area: str, counts: list[str], measure: str = "Number") -> list:
    """One area's six outcomes in one year, as StatsWales gives them."""
    return [
        f'"{count}","{measure}",{year},{area},"{outcome} (Section {section})",'
        for count, (outcome, section) in zip(counts, OUTCOMES.items(), strict=True)
    ]


# Invented counts. Wales and its regions have rows of their own, and each
# count also comes as a rate. Swansea's main duty counts are held back.
CARDIFF_2026 = ["1377", "984", "1791", "906", "804", "720"]
TABLE = "\n".join(
    [
        HEADER,
        *_rows("2025-26", "Wales", ["7662", "4671", "12195", "3351", "7020", "5013"]),
        *_rows(
            "2025-26",
            "South East Wales",
            ["3000", "2000", "5000", "1500", "3000", "2500"],
        ),
        *_rows("2025-26", "Cardiff", CARDIFF_2026),
        *_rows(
            "2025-26",
            "Cardiff",
            ["87", "62", "113", "57", "51", "46"],
            "Rate per 10,000 households",
        ),
        *_rows("2025-26", "Swansea", ["600", "390", "810", "300", "", ""]),
        *_rows("2024-25", "Cardiff", ["1200", "870", "1650", "840", "750", "660"]),
    ]
)
COLUMNS = [
    "geography_code",
    "geography_name",
    "year",
    "prevention_households",
    "prevention_successful",
    "relief_households",
    "relief_successful",
    "main_duty_households",
    "main_duty_discharged",
]


def _serve(monkeypatch: pytest.MonkeyPatch, table: str = TABLE) -> MagicMock:
    """Answer for the StatsWales table, as its API would, with a byte-order mark."""
    return serve_gov_uk(monkeypatch, {}, {wales.DATA_URL: f"\ufeff{table}".encode()})


def _read(year: str) -> nw.DataFrame:
    return nw.from_native(load_homelessness_wales(year), eager_only=True)


def test_each_council_has_its_latest_year(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch)

    table = _read("latest")

    assert table.columns == COLUMNS
    assert table["geography_code"].to_list() == ["W06000015", "W06000011"]
    assert table["year"].to_list() == ["2025-26", "2025-26"]
    cardiff = table.filter(nw.col("geography_name") == "Cardiff").rows()
    assert cardiff == [
        ("W06000015", "Cardiff", "2025-26", 1377, 984, 1791, 906, 804, 720)
    ]
    swansea = table.filter(nw.col("geography_name") == "Swansea")
    assert swansea["relief_households"].to_list() == [810]
    assert swansea["main_duty_households"].is_null().to_list() == [True]
    assert swansea["main_duty_discharged"].is_null().to_list() == [True]


def test_a_year_is_named_as_statswales_writes_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(monkeypatch)

    table = _read(" 2024-25 ")

    assert table.select("geography_name", "year", "relief_households").rows() == [
        ("Cardiff", "2024-25", 1650)
    ]


def test_every_year_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch)

    table = _read("all")

    assert sorted(
        zip(table["geography_name"].to_list(), table["year"].to_list(), strict=True)
    ) == [
        ("Cardiff", "2024-25"),
        ("Cardiff", "2025-26"),
        ("Swansea", "2025-26"),
    ]


def test_a_year_the_table_does_not_hold_says_which_it_does(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(monkeypatch)

    with pytest.raises(ValueError, match="runs from 2024-25 to 2025-26"):
        load_homelessness_wales("2010-11")


def test_a_year_that_is_not_one_is_refused_before_anything_is_fetched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    statswales = _serve(monkeypatch)

    with pytest.raises(ValueError, match="'latest', 'all', or a financial year"):
        load_homelessness_wales("last year")
    assert statswales.call_count == 0


def test_the_year_must_be_named() -> None:
    with pytest.raises(TypeError):
        load_homelessness_wales()  # type: ignore[call-arg]


@pytest.mark.parametrize(
    ("table", "what"),
    [
        (TABLE.replace(",Outcomes,", ",Outcome,", 1), "no column 'Outcomes'"),
        ("\n".join([HEADER, *_rows("2025-26", "Wales", CARDIFF_2026)]), "no council"),
        (
            "\n".join(
                [TABLE, *_rows("2025-26", "The Vale of Glamorgan", CARDIFF_2026)]
            ),
            "'The Vale of Glamorgan'",
        ),
        ("\n".join([TABLE, *_rows("2025-26", "Cardiff", CARDIFF_2026)]), "twice"),
        (TABLE.replace('"1377"', '"about 1,400"', 1), "'about 1,400'"),
    ],
)
def test_a_changed_layout_says_which_source_changed(
    monkeypatch: pytest.MonkeyPatch, table: str, what: str
) -> None:
    _serve(monkeypatch, table)

    with pytest.raises(ValueError, match="StatsWales's homelessness") as caught:
        load_homelessness_wales("latest")
    assert what in str(caught.value)
    assert "may have moved or changed" in str(caught.value)


def test_a_count_written_with_a_comma_is_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(monkeypatch, TABLE.replace('"1377"', '"1,377"', 1))

    table = _read("latest")

    cardiff = table.filter(nw.col("geography_name") == "Cardiff")
    assert cardiff["prevention_households"].to_list() == [1377]


def test_an_outcome_the_loader_does_not_read_is_left_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    unsuccessful = (
        f'"300","Number",2025-26,Cardiff,"Unsuccessful - {PREVENTION} (Section 66)",'
    )
    _serve(monkeypatch, "\n".join([TABLE, unsuccessful]))

    table = _read("latest")

    cardiff = table.filter(nw.col("geography_name") == "Cardiff")
    assert cardiff["prevention_successful"].to_list() == [984]


def test_a_note_below_the_figures_is_left_out(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, "\n".join([TABLE, "Source: Welsh Government"]))

    table = _read("latest")

    assert table["geography_name"].to_list() == ["Cardiff", "Swansea"]


def test_the_table_is_fetched_once_until_caches_are_cleared(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    statswales = _serve(monkeypatch)

    load_homelessness_wales("latest")
    load_homelessness_wales("all")
    fetched_once = statswales.call_count
    clear_caches()
    load_homelessness_wales("latest")

    assert fetched_once == 1
    assert statswales.call_count == 2


def test_clearing_the_homelessness_cache_forgets_wales_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    statswales = _serve(monkeypatch)

    load_homelessness_wales("latest")
    homelessness.clear_cache()
    load_homelessness_wales("latest")

    assert statswales.call_count == 2
