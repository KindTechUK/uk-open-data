"""Checks that the package ships its PEP 561 typed marker."""

from pathlib import Path

import tomllib

ROOT = Path(__file__).parent.parent
PACKAGE = ROOT / "src" / "uk_open_data"


def test_py_typed_marker_exists() -> None:
    assert (PACKAGE / "py.typed").is_file()


def test_pyproject_includes_py_typed_in_package_data() -> None:
    with (ROOT / "pyproject.toml").open("rb") as handle:
        config = tomllib.load(handle)
    package_data = config["tool"]["setuptools"]["package-data"]
    assert "py.typed" in package_data.get("uk_open_data", [])
