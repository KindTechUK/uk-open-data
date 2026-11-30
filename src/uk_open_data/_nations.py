"""The four nations of the UK, named once for the whole package.

An area code starts with its nation's letter: E for England, W for Wales, S
for Scotland and N for Northern Ireland, whose small areas also start with 95.
"""

from collections.abc import Iterable

NATIONS = {"E": "England", "W": "Wales", "S": "Scotland", "N": "Northern Ireland"}
# Each nation as a word before a noun, such as "the English index".
ADJECTIVES = {"E": "English", "W": "Welsh", "S": "Scottish", "N": "Northern Irish"}


def nation_of(code: str) -> str | None:
    """Return the letter of the nation an area code is in, or None."""
    first = str(code)[:1].upper()
    if first == "9":
        return "N"
    return first if first in NATIONS else None


def nations_label(nations: Iterable[str], joined_by: str = "and") -> str:
    """Name some nations in UK order, such as "England and Wales".

    Args:
        nations: The letters of the nations, such as "E" and "W".
        joined_by: The word before the last nation: "and", or "or".
    """
    wanted = set(nations)
    names = [name for letter, name in NATIONS.items() if letter in wanted]
    if len(names) < 2:
        return "".join(names)
    return f"{', '.join(names[:-1])} {joined_by} {names[-1]}"
