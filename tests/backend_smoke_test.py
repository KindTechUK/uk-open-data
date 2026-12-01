"""Smoke-test an installed KindTech distribution with one DataFrame backend."""

import sys
from unittest import mock

from uk_open_data.ons import list_tables, load_ons


def main() -> None:
    """Verify KindTech selects and uses the requested isolated backend."""
    expected_backend = sys.argv[1]
    tables = list_tables()
    actual_backend = type(tables).__module__.partition(".")[0]

    assert actual_backend == expected_backend
    assert len(tables) > 0
    assert set(tables.columns) == {"id", "name", "sourceName"}
    check_a_long_table_loads_whole()


def check_a_long_table_loads_whole() -> None:
    """A Nomis table whose last row holds a decimal loads, past its 100th row.

    Polars sets a column's type from the rows it reads first, so a column of
    whole numbers that ends in a decimal must still load.
    """
    rows = "".join(f"{row},{row},151\n" for row in range(150))
    answer = mock.MagicMock(
        text=f"OBS_VALUE,RECORD_OFFSET,RECORD_COUNT\n{rows}12.5,150,151\n"
    )
    with mock.patch("uk_open_data._http.requests.get", return_value=answer):
        table = load_ons("NM_1_1")

    assert len(table) == 151
    assert list(table["obs_value"])[-1] == 12.5


if __name__ == "__main__":
    main()
