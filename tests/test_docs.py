"""Checks on the words in the README, the docs and the examples."""

from pathlib import Path

ROOT = Path(__file__).parent.parent

# These files keep "bame" in their names, because links point at them.
KEPT_FILE_NAMES = ("sobus-bame-analysis", "sobus_bame_referrals")


def _without_kept_file_names(line: str) -> str:
    for name in KEPT_FILE_NAMES:
        line = line.replace(name, "")
    return line


def test_the_docs_and_examples_say_ethnic_minorities_not_bame():
    pages = [
        ROOT / "README.md",
        ROOT / "mkdocs.yml",
        *sorted((ROOT / "docs").rglob("*.md")),
        *sorted((ROOT / "examples").glob("*.py")),
    ]
    says_bame = [
        f"{page.relative_to(ROOT)}:{number}"
        for page in pages
        for number, line in enumerate(page.read_text(encoding="utf-8").splitlines(), 1)
        if "bame" in _without_kept_file_names(line).lower()
    ]
    assert says_bame == []
