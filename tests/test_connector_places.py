"""Tests for the connector's "describe a place".

The deprivation download and postcodes.io are replaced with small stand-ins so
the tests are isolated and repeatable.
"""

import json

import connector_fakes as fakes
import pytest
import requests

from uk_open_data.analyses import _deprivation
from uk_open_data.connector import describe_place, places
from uk_open_data.postcodes import offline

pytestmark = pytest.mark.usefixtures("england")


def _figure(answer: dict, figure_id: str) -> object:
    """The value of one figure in an answer."""
    return next(f["value"] for f in answer["figures"] if f["id"] == figure_id)


def test_local_authority_by_name() -> None:
    answer = describe_place("Lewisham")

    assert answer["status"] == "found"
    assert answer["place"] == {
        "kind": "local_authority",
        "code": "E09000023",
        "name": "Lewisham",
        "matched_from": "name",
        "coverage": "England",
    }
    assert _figure(answer, "neighbourhoods") == 4
    assert _figure(answer, "residents") == 7000
    assert _figure(answer, "share_neighbourhoods_most_deprived_10") == 25.0
    assert _figure(answer, "share_neighbourhoods_most_deprived_20") == 50.0
    # 1,500 + 1,700 of 7,000 residents live in deciles 1 and 2.
    assert _figure(answer, "share_residents_most_deprived_20") == 45.7
    # The same 3,200 residents out of England's 16,500.
    assert _figure(answer, "england_share_residents_most_deprived_20") == 19.4


def test_a_council_is_found_by_an_older_code(monkeypatch: pytest.MonkeyPatch) -> None:
    # An index that lists Sheffield by today's code. E08000019 was its code
    # until 31 March 2025.
    index = fakes.england_frame()
    newcastle = index["lad_code"] == "E08000021"
    index.loc[newcastle, ["lad_code", "lad_name"]] = ["E08000039", "Sheffield"]
    monkeypatch.setattr(
        _deprivation,
        "load_imd",
        lambda nation="UK", year=None: (
            fakes.wales_frame() if nation == "Wales" else index
        ),
    )
    places.clear_cache()

    answer = describe_place("E08000019")

    assert answer["place"]["code"] == "E08000039"
    assert answer["place"]["name"] == "Sheffield"
    assert (
        "E08000019 was Sheffield's code until 31 March 2025. The council for it "
        "today is Sheffield (E08000039)."
    ) in answer["warnings"]


def test_local_authority_tables() -> None:
    answer = describe_place("E09000023")
    by_decile, by_domain = answer["tables"]

    assert answer["place"]["matched_from"] == "local_authority_code"
    assert by_decile["id"] == "by_decile"
    assert [row["neighbourhoods"] for row in by_decile["rows"]] == [
        1, 1, 0, 0, 1, 0, 0, 0, 0, 1,
    ]  # fmt: skip
    assert by_decile["rows"][0]["share_of_residents"] == 21.4
    # Income follows the overall decile, so it is the most widespread domain.
    assert by_domain["rows"][0] == {
        "domain": "Income",
        "neighbourhoods_most_deprived_20": 2,
        "share_of_neighbourhoods": 50.0,
    }
    assert set(by_decile["columns"]) == set(by_decile["rows"][0])


@pytest.mark.parametrize(
    ("asked", "expected"),
    [
        ("lewisham council", "Lewisham"),
        ("London Borough of Lewisham", "Lewisham"),
        ("Bristol", "Bristol, City of"),
        ("Bristol City Council", "Bristol, City of"),
        ("Durham", "County Durham"),
        ("newcastle-under-lyme", "Newcastle-under-Lyme"),
    ],
)
def test_council_names_are_matched_loosely(asked: str, expected: str) -> None:
    assert describe_place(asked)["place"]["name"] == expected


def test_ambiguous_name_asks_the_person_to_choose() -> None:
    answer = describe_place("Newcastle")

    assert answer["status"] == "choose"
    assert [match["name"] for match in answer["matches"]] == [
        "Newcastle upon Tyne",
        "Newcastle-under-Lyme",
    ]
    assert "figures" not in answer


@pytest.mark.parametrize("name", ["London", "Greater London"])
def test_london_as_a_whole_asks_which_of_its_councils(name: str) -> None:
    answer = describe_place(name)

    assert answer["status"] == "choose"
    names = [match["name"] for match in answer["matches"]]
    assert len(names) == 33
    assert names[:3] == ["Barking and Dagenham", "Barnet", "Bexley"]
    assert {"City of London", "Westminster"} <= set(names)
    assert "figures" not in answer


def test_a_county_asks_which_of_its_districts() -> None:
    # The county's districts, and South Gloucestershire, which its ceremonial
    # county also holds.
    answer = describe_place("Gloucestershire")

    assert answer["status"] == "choose"
    assert [match["name"] for match in answer["matches"]] == [
        "Cheltenham",
        "Cotswold",
        "Forest of Dean",
        "Gloucester",
        "South Gloucestershire",
        "Stroud",
        "Tewkesbury",
    ]
    assert "figures" not in answer


def test_a_county_lists_only_the_districts_the_index_holds() -> None:
    # The small England of the tests holds one of Staffordshire's eight
    # districts and none of Hampshire's.
    answer = describe_place("Staffordshire")

    assert answer["status"] == "choose"
    assert answer["matches"] == [
        {"kind": "local_authority", "code": "E07000195", "name": "Newcastle-under-Lyme"}
    ]
    assert describe_place("E07000195")["status"] == "found"
    assert describe_place("Hampshire")["status"] == "not_found"


def test_a_name_only_part_of_a_councils_asks_which_is_meant() -> None:
    """Tyneside names no council or area, so those it is part of are offered."""
    answer = describe_place("Tyneside")

    assert answer["status"] == "choose"
    assert answer["matches"] == [
        {"kind": "local_authority", "code": "E08000022", "name": "North Tyneside"},
        {"kind": "local_authority", "code": "E08000023", "name": "South Tyneside"},
    ]
    assert answer["message"] == (
        "That is part of the name of each local authority listed, so it may "
        "mean one of them or a wider area, such as a county. This describes one "
        "local authority at a time. Ask which one is meant, then call again with "
        "its code."
    )
    assert "figures" not in answer


# Kent: the county's districts, and Medway, which its police force and its
# ceremonial county cover.
_KENT = [
    "Ashford",
    "Canterbury",
    "Dartford",
    "Dover",
    "Folkestone and Hythe",
    "Gravesham",
    "Maidstone",
    "Medway",
    "Sevenoaks",
    "Swale",
    "Thanet",
    "Tonbridge and Malling",
    "Tunbridge Wells",
]
# Kent the county, which Kent County Council serves: the same, without Medway.
_KENT_COUNTY = [name for name in _KENT if name != "Medway"]


# What a name of several areas of different sizes adds, after how many they hold.
_KENT_NOTE = (
    " The county holds 12 of them (E10000016). To use the county alone, give its code."
)


@pytest.mark.parametrize(
    ("place", "councils", "said", "note"),
    [
        (
            "Merseyside",
            ["Knowsley", "Liverpool", "Sefton", "St. Helens", "Wirral"],
            "name of a police force area and a ceremonial county, which together "
            "hold 5",
            "",
        ),
        (
            "Liverpool City Region",
            ["Halton", "Knowsley", "Liverpool", "Sefton", "St. Helens", "Wirral"],
            "name of a combined authority, which holds 6",
            "",
        ),
        (
            "Kent",
            _KENT,
            "name of a county, a police force area and a ceremonial county, which "
            "together hold 13",
            _KENT_NOTE,
        ),
        (
            # The region, which holds the combined authority of that name.
            "North East",
            [
                "County Durham",
                "Darlington",
                "Gateshead",
                "Hartlepool",
                "Middlesbrough",
                "Newcastle upon Tyne",
                "North Tyneside",
                "Northumberland",
                "Redcar and Cleveland",
                "South Tyneside",
                "Stockton-on-Tees",
                "Sunderland",
            ],
            "name of a region and a combined authority, which together hold 12",
            " The combined authority holds 7 of them (E47000014). To use the "
            "combined authority alone, give its code.",
        ),
        (
            # A ceremonial county, which no ONS lookup lists.
            "Berkshire",
            [
                "Bracknell Forest",
                "Reading",
                "Slough",
                "West Berkshire",
                "Windsor and Maidenhead",
                "Wokingham",
            ],
            "name of a ceremonial county, which holds 6",
            "",
        ),
        (
            "Tyne and Wear",
            [
                "Gateshead",
                "Newcastle upon Tyne",
                "North Tyneside",
                "South Tyneside",
                "Sunderland",
            ],
            "name of a ceremonial county, which holds 5",
            "",
        ),
        (
            # An area's code is that one area, so it says nothing of others.
            "E23000032",
            _KENT,
            "code of a police force area, which holds 13",
            "",
        ),
    ],
)
def test_a_wider_area_asks_which_of_its_councils(
    place: str, councils: list[str], said: str, note: str
) -> None:
    answer = describe_place(place)

    assert answer["status"] == "choose"
    assert [match["name"] for match in answer["matches"]] == councils
    assert answer["message"] == (
        f"That is the {said} local authorities.{note} This describes one at a "
        "time. Ask which one is meant, then call again with its code."
    )
    assert "figures" not in answer


def test_an_area_of_four_kinds_names_each() -> None:
    answer = describe_place("West Midlands")

    assert answer["status"] == "choose"
    assert answer["message"] == (
        "That is the name of a region, a police force area, a combined authority "
        "and a ceremonial county, which together hold 30 local authorities. The "
        "police force area, the combined authority and the ceremonial county hold "
        "7 of them (E23000014, E47000007). To use the police force area or the "
        "combined authority alone, give its code. This describes one at a time. "
        "The figures here cover only those listed. Ask which one is meant, then "
        "call again with its code."
    )


def test_a_council_named_like_a_wider_area_says_what_else_it_holds() -> None:
    answer = describe_place("Durham")

    assert answer["status"] == "found"
    assert answer["place"]["name"] == "County Durham"
    assert (
        "County Durham is read as the council. A police force area of that name "
        "also holds Darlington (E23000008), and a ceremonial county Darlington, "
        "Hartlepool and Stockton-on-Tees. The ceremonial county holds only part of "
        "Stockton-on-Tees, but figures are for the whole council. Ask for them by "
        "name to describe them too."
    ) in answer["warnings"]


def test_a_council_the_index_does_not_hold_is_not_offered_by_name() -> None:
    # The small England of the tests holds North Yorkshire but not York, which
    # would not be found when asked for by name.
    [warning] = describe_place("North Yorkshire")["warnings"]

    assert warning.endswith(
        "Ask for them by name to describe them too. The figures here do not cover York."
    )
    assert describe_place("York")["status"] == "not_found"


# Kent County Council serves the county's districts, not Medway, and the
# county's code is the county alone too.
@pytest.mark.parametrize(
    ("place", "given"), [("Kent County Council", "name"), ("E10000016", "code")]
)
def test_the_county_alone_is_its_districts_without_the_police_force_area(
    place: str, given: str
) -> None:
    answer = describe_place(place)

    assert answer["status"] == "choose"
    assert [match["name"] for match in answer["matches"]] == _KENT_COUNTY
    assert answer["message"] == (
        f"That is the {given} of a county, which holds 12 local authorities. This "
        "describes one at a time. Ask which one is meant, then call again with "
        "its code."
    )


def test_a_name_in_wider_areas_names_them() -> None:
    answer = describe_place("Midlands")

    assert answer["status"] == "not_found"
    assert answer["message"] == (
        "No local authority in England or Wales matched. Try the council's name, "
        "a postcode district such as SE13, or an area code. These wider areas "
        "have that in their name: East Midlands, West Midlands. Ask for one by "
        "name to list its local authorities."
    )


def test_a_list_cut_short_says_how_many_matched() -> None:
    answer = describe_place("North")

    assert answer["status"] == "choose"
    assert len(answer["matches"]) == 10
    assert answer["message"] == (
        "That is part of the name of each local authority listed, so it may mean "
        "one of them or a wider area, such as a county. This describes one local "
        "authority at a time. Ask which one is meant, then call again with its "
        "code. 14 local authorities have that in their name, and the first 10 are "
        "listed: ask for more of the name to narrow it. These wider areas have "
        "that in their name: North East, North Wales, North West, York and North "
        "Yorkshire. Ask for one by name to list its local authorities."
    )


def test_unknown_name_is_not_found_and_not_repeated() -> None:
    answer = describe_place("Atlantis-on-Sea")

    assert answer["status"] == "not_found"
    assert "atlantis" not in json.dumps(answer).lower()


def test_neighbourhood_by_code() -> None:
    answer = describe_place("e01000002")

    assert answer["status"] == "found"
    assert answer["place"]["kind"] == "neighbourhood"
    assert answer["place"]["local_authority"] == {
        "code": "E09000023",
        "name": "Lewisham",
    }
    assert _figure(answer, "imd_decile") == 2
    assert _figure(answer, "imd_rank") == 2
    assert _figure(answer, "residents") == 1700
    assert (
        _figure(answer, "local_authority_share_neighbourhoods_most_deprived_20") == 50.0
    )
    assert answer["tables"][0]["rows"][0] == {
        "domain": "Income",
        "decile": 2,
        "rank": 2,
    }


def test_unknown_neighbourhood_code() -> None:
    assert describe_place("E01999999")["status"] == "not_found"


@pytest.mark.parametrize("code", ["S01006506", "N00000001"])
def test_other_nations_are_not_covered(code: str) -> None:
    assert describe_place(code)["status"] == "not_covered"


@pytest.mark.parametrize(
    "name", ["Cardiff", "cardiff council", "City of Cardiff Council", "W06000015"]
)
def test_a_welsh_council_is_described_from_the_welsh_index(name: str) -> None:
    answer = describe_place(name)

    assert answer["status"] == "found"
    assert answer["place"]["code"] == "W06000015"
    assert answer["place"]["coverage"] == "Wales"
    assert [source["id"] for source in answer["sources"]] == [
        "wimd-2025",
        "nomis-nm_2014_1",
    ]
    # Neither Cardiff neighbourhood is in deciles 1 or 2.
    assert _figure(answer, "share_neighbourhoods_most_deprived_20") == 0.0
    # 1,745 + 1,602 of Wales's 7,457 residents live in deciles 1 and 2.
    assert _figure(answer, "wales_share_residents_most_deprived_20") == 44.9
    assert "Deciles compare neighbourhoods across Wales only." in " ".join(
        answer["caveats"]
    )


def test_a_scottish_council_beginning_with_w_does_not_load_wales(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[str] = []

    def load_imd(nation: str = "UK", year: int | None = None) -> object:
        asked.append(nation)
        return fakes.load_imd(nation, year)

    monkeypatch.setattr(_deprivation, "load_imd", load_imd)
    monkeypatch.setattr(
        places, "lookup_outcodes", lambda outcode: fakes.outcode_frame("West Lothian")
    )

    answer = describe_place("EH54")

    assert answer["status"] == "not_covered"
    assert "Wales" not in asked


@pytest.mark.parametrize("code", ["S01006506", "N00000001"])
def test_another_nations_code_does_not_say_wales(code: str) -> None:
    assert "in Wales" not in describe_place(code)["message"]


@pytest.mark.parametrize("name", ["Atlantis", "the", "council"])
def test_a_name_that_is_no_council_in_england_or_wales_is_not_found(name: str) -> None:
    assert describe_place(name)["status"] == "not_found"


@pytest.mark.parametrize(
    "name",
    ["Edinburgh", "Glasgow City Council", "Highland", "Belfast", "Orkney", "Derry"],
)
def test_a_council_in_another_nation_named_in_words_is_not_covered(name: str) -> None:
    assert describe_place(name)["status"] == "not_covered"


def test_an_english_match_wins_over_a_welsh_name() -> None:
    # "Newcastle" is in two English names and in no Welsh one; "Lewisham" is
    # English only. Neither answer may change.
    assert describe_place("Newcastle")["status"] == "choose"
    assert describe_place("Lewisham")["status"] == "found"


@pytest.mark.parametrize("asked", [" zz99 9kc ", "ZZ999KC", "zz99  9KC"])
def test_a_full_postcode_is_not_accepted_or_looked_up(
    asked: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(places, "lookup_outcodes", _no_network)

    answer = describe_place(asked)

    assert answer["status"] == "not_accepted"
    assert "first half of the postcode" in answer["message"]
    assert "ZZ99" not in json.dumps(answer).upper()
    assert set(answer) == {"status", "message", "coverage"}


@pytest.mark.parametrize(
    "asked",
    [
        "12 High Street, Northbank",
        "Flat 3, 10 Acacia Road",
        "221b Baker St",
        "unit 4 riverside way, lewisham",
        "Community Hall, ZZ99 9KC",
        "Lewisham zz999kc",
    ],
)
def test_a_street_address_is_not_accepted_or_looked_up(
    asked: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(places, "lookup_outcodes", _no_network)

    answer = describe_place(asked)

    # The message is fixed text, so nothing of the address can be in it.
    assert answer == {
        "status": "not_accepted",
        "message": places.ADDRESS,
        "coverage": "England and Wales",
    }
    assert "Do not send an address" in places.ADDRESS


@pytest.mark.parametrize(
    "asked",
    [
        "Lewisham",
        "E09000023",
        "E01000001",
        "Newcastle upon Tyne",
        "Lewisham 2021",
        "St Helens",
        "Kingston upon Hull, City of",
        "Hill Road",
    ],
)
def test_a_place_is_not_taken_for_an_address(asked: str) -> None:
    assert describe_place(asked)["status"] != "not_accepted"


def test_postcode_district_in_one_authority(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        places, "lookup_outcodes", lambda outcode: fakes.outcode_frame("Lewisham")
    )

    answer = describe_place("zz99")

    assert answer["status"] == "found"
    assert answer["place"]["name"] == "Lewisham"
    assert answer["place"]["matched_from"] == "postcode_district"
    assert "not a statistical area" in answer["warnings"][0]
    assert answer["privacy"]["sent_to_third_parties"]


def test_postcode_district_across_authorities(monkeypatch: pytest.MonkeyPatch) -> None:
    # "Bristol, City of" holds a comma, as the joined list from postcodes.io does.
    # Cardiff is in Wales: a district across the border offers both nations.
    monkeypatch.setattr(
        places,
        "lookup_outcodes",
        lambda outcode: fakes.outcode_frame("Bristol, City of, County Durham, Cardiff"),
    )

    answer = describe_place("ZZ99")

    assert answer["status"] == "choose"
    assert {match["name"] for match in answer["matches"]} == {
        "Bristol, City of",
        "County Durham",
        "Cardiff",
    }


def test_unknown_postcode_district(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        places, "lookup_outcodes", lambda outcode: fakes.outcode_frame(None)
    )

    assert describe_place("ZZ99")["status"] == "not_found"


def test_unreachable_source_is_reported_plainly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def offline(*args: object, **kwargs: object) -> object:
        raise requests.ConnectionError("no route")

    places.clear_cache()
    monkeypatch.setattr(_deprivation, "load_imd", offline)

    answer = describe_place("Lewisham")

    assert answer["status"] == "unavailable"
    assert "no route" not in json.dumps(answer)


def test_a_source_that_does_not_hold_the_figures_is_not_asked_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A 410 is the same next time, so waiting a minute will not help (#226)."""

    def not_there(*args: object, **kwargs: object) -> object:
        response = requests.Response()
        response.status_code = 410
        raise requests.HTTPError("410 Gone", response=response)

    monkeypatch.setattr(_deprivation, "load_imd", not_there)

    answer = describe_place("Lewisham")

    assert answer["status"] == "unavailable"
    assert answer["message"] == (
        "A data source answered that it does not hold the figures asked for. "
        "Asking again will not help: the source may have moved."
    )


@pytest.mark.parametrize(
    "error", [fakes.refused(403), requests.exceptions.SSLError("certificate refused")]
)
def test_a_failure_that_will_happen_again_is_not_asked_again(
    error: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A source that turns the request away does so next time too (#249)."""

    def refuse(*args: object, **kwargs: object) -> object:
        raise error

    monkeypatch.setattr(_deprivation, "load_imd", refuse)

    answer = describe_place("Lewisham")

    assert answer["status"] == "unavailable"
    assert answer["message"] == (
        "A data source turned the request away, or could not be reached safely. "
        "Asking again will not help: this is a fault on the server or the "
        "source, not in what you asked."
    )


def test_empty_place() -> None:
    assert describe_place("   ")["status"] == "not_found"


def test_answers_do_not_share_state() -> None:
    first = describe_place("Lewisham")
    first["caveats"].clear()
    first["sources"][0]["name"] = "changed"

    second = describe_place("Lewisham")

    assert second["caveats"]
    assert second["sources"][0]["name"].startswith("English Indices of Deprivation")


def _no_network(*args: object, **kwargs: object) -> object:
    """Stand in for postcodes.io and fail if it is asked anything."""
    raise AssertionError("postcodes.io was asked when it must not be")


@pytest.fixture
def table_only(postcode_table: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """A postcode table is installed and postcodes.io must not be asked."""
    monkeypatch.setattr(places, "lookup_outcodes", _no_network)


@pytest.mark.usefixtures("table_only")
class TestWithAPostcodeTable:
    """With a table on this machine, no postcode is sent anywhere."""

    @pytest.mark.parametrize("asked", ["zz99 9kc", "ZZ99 7VC", "CF10 1VC"])
    def test_a_full_postcode_is_not_accepted_with_a_table_either(
        self, asked: str
    ) -> None:
        answer = describe_place(asked)

        assert answer["status"] == "not_accepted"
        assert "privacy" not in answer
        assert asked.upper() not in json.dumps(answer).upper()

    def test_postcode_district_across_authorities(self) -> None:
        answer = describe_place("ZZ99")

        assert answer["status"] == "choose"
        assert [match["code"] for match in answer["matches"]] == [
            "E08000021",
            "E09000023",
        ]
        assert answer["privacy"]["sent_to_third_parties"] == []

    def test_welsh_postcode_district_is_described_from_the_welsh_index(
        self,
    ) -> None:
        answer = describe_place("CF10")

        assert answer["status"] == "found"
        assert answer["place"]["name"] == "Cardiff"
        assert answer["sources"][0]["id"] == "wimd-2025"

    def test_unknown_postcode_district(self) -> None:
        assert describe_place("AB1")["status"] == "not_found"


def test_damaged_postcode_table_is_reported_plainly(
    empty_data_dir, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty_data_dir.mkdir(parents=True)
    (empty_data_dir / offline.TABLE_FILE_NAME).write_bytes(b"not a table")
    monkeypatch.setattr(places, "lookup_outcodes", _no_network)

    answer = describe_place("ZZ99")

    assert answer["status"] == "unavailable"
    # Asking again would read the same table (#249).
    assert answer["message"] == (
        "The postcode table kept on this server could not be read. This is a "
        "fault on the server, not in what you asked."
    )
    assert "ZZ99" not in json.dumps(answer).upper()
