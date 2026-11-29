"""
Unit tests for what is left of the package's old name, ``kindtech``.

``kindtech`` is no longer published and ``import kindtech`` is gone, but a data
folder or environment variable set up under the old name still works.
"""

import subprocess
import sys

import pytest

from uk_open_data.postcodes import offline


def _python(code: str, *flags: str) -> subprocess.CompletedProcess:
    """Run a few lines in a new Python process."""
    return subprocess.run(
        [sys.executable, *flags, "-c", code],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_the_new_name_gives_no_warning():
    done = _python("import uk_open_data.analyses", "-W", "error::DeprecationWarning")
    assert done.returncode == 0, done.stderr


# --- the data folder --------------------------------------------------------


@pytest.fixture
def no_folder_named(monkeypatch, tmp_path):
    """Name no data folder, and keep the cache under a temporary folder."""
    monkeypatch.delenv(offline.DATA_DIR_VARIABLE, raising=False)
    monkeypatch.delenv(offline.OLD_DATA_DIR_VARIABLE, raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    return tmp_path


def test_the_new_variable_names_the_data_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("UK_OPEN_DATA_DIR", str(tmp_path / "new"))
    monkeypatch.setenv("KINDTECH_DATA_DIR", str(tmp_path / "old"))
    assert offline.data_dir() == tmp_path / "new"


def test_the_old_variable_still_names_the_data_folder(monkeypatch, tmp_path):
    monkeypatch.delenv("UK_OPEN_DATA_DIR", raising=False)
    monkeypatch.setenv("KINDTECH_DATA_DIR", str(tmp_path / "old"))
    assert offline.data_dir() == tmp_path / "old"


def test_the_data_folder_has_the_new_name_by_default(no_folder_named):
    assert offline.data_dir() == no_folder_named / "uk-open-data"


def test_an_old_data_folder_is_used_until_there_is_a_new_one(no_folder_named):
    (no_folder_named / "kindtech").mkdir()
    assert offline.data_dir() == no_folder_named / "kindtech"
    (no_folder_named / "uk-open-data").mkdir()
    assert offline.data_dir() == no_folder_named / "uk-open-data"
