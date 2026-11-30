"""Public figures kept on this machine, so they do not have to be fetched.

A kept file is JSON with a ``format`` that names what it holds and a ``note``
that says where the figures came from. Files live in the data folder, beside
the postcode table.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import narwhals.stable.v2 as nw

from uk_open_data.postcodes.offline import data_dir


def kept_file(folder: str, name: str) -> Path:
    """Return where a kept file goes, whether or not it is there."""
    return data_dir() / folder / f"{name}.json"


def write_kept(
    folder: str,
    name: str,
    file_format: str,
    note: str,
    content: dict[str, Any],
    *,
    compact: bool = False,
) -> Path:
    """Write a kept file and return its path.

    A small file is laid out for a person to read. Pass ``compact`` for a
    large table, which is written on one line to keep the file small.
    """
    path = kept_file(folder, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    kept = {"format": file_format, "note": note, **content}
    text = json.dumps(kept, indent=None if compact else 1)
    path.write_text(text + "\n", encoding="utf-8")
    return path


def read_kept(folder: str, name: str, file_format: str) -> dict[str, Any] | None:
    """Read a kept file.

    Returns:
        What the file holds, or None when there is no such file.

    Raises:
        ValueError: If the file is not JSON, or holds something else.
    """
    path = kept_file(folder, name)
    if not path.is_file():
        return None
    kept = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(kept, dict) or kept.get("format") != file_format:
        msg = f"{path.name} is not a {file_format} file."
        raise ValueError(msg)
    if not isinstance(kept.get("note"), str):
        msg = f"{path.name} has no note."
        raise ValueError(msg)
    return kept


def kept_key(path: Path) -> str:
    """Name a kept file as it is now, so a changed file is read again."""
    return f"kept:{path}:{path.stat().st_mtime_ns}"


def table_columns(table: Any) -> dict[str, list[Any]]:
    """Turn a DataFrame or a list of rows into plain lists JSON can hold, by column.

    A missing number becomes None, so the file written is valid JSON.

    Raises:
        ValueError: If a table given as a list is not a list of row dictionaries.
    """
    if isinstance(table, list):
        names = list(table[0]) if table else []
        if not all(isinstance(row, Mapping) for row in table):
            msg = "A table given as a list must be a list of row dictionaries."
            raise ValueError(msg)
        held = {name: [row.get(name) for row in table] for name in names}
    else:
        frame = nw.from_native(table, eager_only=True)
        held = {name: frame[name].to_list() for name in frame.columns}
    return {
        name: [_json_value(value) for value in values] for name, values in held.items()
    }


def _json_value(value: Any) -> Any:
    """Return a cell as a value JSON can hold, with None for a missing number."""
    if value is None or isinstance(value, str | bool | int):
        return value
    if value != value:  # NaN
        return None
    return float(value)
