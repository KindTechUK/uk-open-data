"""Shared helpers for building native DataFrames (pandas or polars).

KindTech is backend-agnostic (Bring Your Own DataFrame): it returns whatever
backend the user has installed. These helpers centralise backend detection and
construction so the ``ons`` and ``postcodes`` modules don't each reimplement it.
"""

import re
from collections.abc import Callable
from importlib import import_module
from io import BytesIO, StringIO
from typing import Any

# A mark in a heading or a cell, such as "[note 3]", "[p]", "(%)" or
# "(provisional)".
_HEADING_MARK = re.compile(r"\[[^\]]*\]|\([^)]*\)")
# A number written as text, once its marks and commas are taken out.
_NUMBER_TEXT = re.compile(r"\d+(?:\.\d+)?")


def get_native_namespace() -> Any:
    """Return the DataFrame backend module to build native frames with.

    KindTech depends only on ``narwhals`` (plus ``requests``), not on pandas or
    polars — users bring whichever they already use. This detects what's
    installed rather than forcing one: polars is tried first (faster, and the
    narwhals-native backend) and pandas second. The order only matters when
    *both* are installed; if neither is, a clear ImportError tells the user to
    install one.
    """
    try:
        return import_module("polars")
    except ImportError:
        pass
    try:
        return import_module("pandas")
    except ImportError:
        pass
    msg = (
        "No DataFrame backend found. "
        "Install pandas or polars: `uv add pandas` or `uv add polars`"
    )
    raise ImportError(msg)


def dicts_to_frame(rows: list[dict]) -> Any:
    """Build a native DataFrame from a list of row dicts.

    Column order follows the keys of the first row. Missing keys in later rows
    are filled with ``None``.
    """
    native_ns = get_native_namespace()
    if not rows:
        return native_ns.DataFrame()
    columns = {key: [row.get(key) for row in rows] for key in rows[0]}
    return native_ns.DataFrame(columns)


def marked_number_or_none(value: Any) -> float | None:
    """A spreadsheet cell as a number, reading a number written as text too.

    A publisher may write a figure it corrected after release as text with a
    mark, such as "4,647 [note 25]", which is read as 4647. A mark alone, such
    as "[x]" for a figure held back, or other text is None, never zero, as for
    :func:`number_or_none`.
    """
    if not isinstance(value, str):
        return number_or_none(value)
    text = _HEADING_MARK.sub("", value).replace(",", "").strip()
    return float(text) if _NUMBER_TEXT.fullmatch(text) else None


def number_or_none(value: Any) -> float | None:
    """A spreadsheet cell as a number, or None when it holds no number.

    A cell of text, such as a mark for a figure held back, or one that is
    empty, is None, never zero. A true or false cell is not a number.
    """
    if isinstance(value, int | float) and not isinstance(value, bool):
        return float(value)
    return None


def text_or_blank(value: Any) -> str:
    """A spreadsheet cell as text, stripped, with an empty cell blank.

    An empty cell is "", never the text "None".
    """
    return "" if value is None else str(value).strip()


def plain_heading(heading: str) -> str:
    """A column heading without its line breaks and its marks.

    Publishers add marks to headings, such as "[note 3]", "[p]" for
    provisional or "(%)", and renumber or change them between releases. Taking
    them out lets a loader find a column by its words alone.
    """
    return " ".join(_HEADING_MARK.sub("", heading).split())


def csv_to_frame(text: str) -> Any:
    """Parse CSV text into a native DataFrame using the available backend.

    Each column's type is set from all its rows. Polars would otherwise look
    at the first 100 only, and fail on a long table whose later rows hold a
    decimal or text, such as a whole Nomis table.
    """
    native_ns = get_native_namespace()
    if native_ns.__name__ == "polars":
        return native_ns.read_csv(StringIO(text), infer_schema_length=None)
    return native_ns.read_csv(StringIO(text))


def read_spreadsheet_rows(
    content: bytes,
    sheet_name: str,
    header_row: int | str | Callable[[list[Any]], bool] = 0,
) -> list[dict[str, Any]]:
    """Read one sheet of an XLSX/ODS workbook into a list of row dicts.

    Uses ``python-calamine`` (one fast reader for both formats). ``header_row``
    is the 0-based index of the header line, or, for a sheet whose title runs
    to a varying number of lines, the text in the first cell of the header
    line, marks such as "[note 2]" aside, or a test that is true of the header
    line's cells. Rows above it are
    ignored. Header cells are stringified and stripped; fully empty rows are
    dropped.

    Raises:
        ValueError: If the content is not a workbook, it has no such sheet, or
            the sheet has no such header row.
    """
    try:
        from python_calamine import CalamineError, CalamineWorkbook
    except ImportError as exc:
        msg = (
            "Reading XLSX/ODS sources needs python-calamine. "
            "Install it: `uv add python-calamine`"
        )
        raise ImportError(msg) from exc

    try:
        rows = (
            CalamineWorkbook.from_filelike(BytesIO(content))
            .get_sheet_by_name(sheet_name)
            .to_python()
        )
    except CalamineError as error:
        msg = f"The file is not a workbook with a sheet called '{sheet_name}'."
        raise ValueError(msg) from error
    if isinstance(header_row, str):
        header_row = _first_cell_is(header_row)
    if not isinstance(header_row, int):
        header_row = _first_row(rows, header_row, sheet_name)
    if header_row >= len(rows):
        msg = f"The sheet '{sheet_name}' has no row {header_row + 1}."
        raise ValueError(msg)
    header = [str(cell).strip() for cell in rows[header_row]]
    return [
        dict(zip(header, row, strict=False))
        for row in rows[header_row + 1 :]
        if any(cell not in (None, "") for cell in row)
    ]


def _first_cell_is(first_cell: str) -> Callable[[list[Any]], bool]:
    """A test that is true of a row whose first cell is ``first_cell``.

    Marks such as "[note 2]" are set aside on both sides, so a header is found
    when a publisher adds or renumbers a note on it.
    """
    wanted = plain_heading(first_cell)
    return lambda row: bool(row) and plain_heading(str(row[0])) == wanted


def _first_row(
    rows: list[list[Any]], is_header: Callable[[list[Any]], bool], sheet_name: str
) -> int:
    """Return the index of the first row that ``is_header`` is true of.

    Raises:
        ValueError: If it is true of no row.
    """
    for index, row in enumerate(rows):
        if is_header(row):
            return index
    msg = f"No row of the sheet '{sheet_name}' is its header."
    raise ValueError(msg)
