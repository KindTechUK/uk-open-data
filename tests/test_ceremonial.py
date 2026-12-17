"""England's ceremonial counties, checked against the Lieutenancies Act 1997."""

from collections import Counter

from uk_open_data.analyses._ceremonial import ceremonial_councils
from uk_open_data.areas import local_authorities


def test_every_english_council_is_in_one_ceremonial_county() -> None:
    """The Act's 48 counties hold every English council once.

    Stockton-on-Tees is the one exception: the Act puts its part north of the
    River Tees in Durham and the rest in North Yorkshire. When a council's code
    changes, as Surrey's will, this fails until the table follows it.
    """
    counties = ceremonial_councils()
    held = Counter(code for councils in counties.values() for code in councils)
    english = {code for code in local_authorities() if code.startswith("E")}

    assert len(counties) == 48
    assert set(held) == english
    assert [code for code, times in held.items() if times > 1] == ["E06000004"]
    assert [
        county for county, councils in counties.items() if "E06000004" in councils
    ] == ["Durham", "North Yorkshire"]
