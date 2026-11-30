"""Checks on the words in the README, the docs and the examples."""

from pathlib import Path

from uk_open_data._nations import nations_label
from uk_open_data.analyses import list_datasets

ROOT = Path(__file__).parent.parent
DATASETS_PAGE = ROOT / "docs" / "api" / "datasets.md"
# The table on the page sits between these, so the test can find it.
TABLE_START = "<!-- datasets:start -->"
TABLE_END = "<!-- datasets:end -->"
DATA_GOV_UK = "https://www.data.gov.uk/collections/"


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
        if "bame" in line.lower()
    ]
    assert says_bame == []


def test_the_datasets_page_lists_every_dataset() -> None:
    page = DATASETS_PAGE.read_text(encoding="utf-8")
    listed = page.split(TABLE_START, 1)[-1].split(TABLE_END, 1)[0].strip()
    expected = _datasets_table()
    assert listed == expected, (
        f"Put this table between the markers in {DATASETS_PAGE.relative_to(ROOT)}:"
        f"\n\n{expected}"
    )


def _datasets_table() -> str:
    """The table of every dataset the package lists, as the page should show it."""
    rows = [
        "| Dataset | Id | Publisher | Topic | Areas | Nations | Licence | Used by "
        "| Can be kept |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for dataset in list_datasets():
        source = dataset.source
        used_by = ", ".join(f"`{analysis}`" for analysis in dataset.used_by)
        rows.append(
            f"| [{_cell(source.name)}]({source.url}) | `{source.id}` "
            f"| {_cell(source.publisher)} "
            f"| [{dataset.topic}]({DATA_GOV_UK}{dataset.topic}) "
            f"| {_cell(dataset.area)} | {nations_label(dataset.nations)} "
            f"| {_cell(source.licence)} | {used_by or 'Loader only'} "
            f"| {'Yes' if dataset.downloads else 'No'} |"
        )
    return "\n".join(rows)


def _cell(text: str) -> str:
    """Text for a table cell, with any bar escaped so it does not split the cell."""
    return text.replace("|", "\\|")
