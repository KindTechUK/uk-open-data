"""Tests for today's council codes, the codes before them, and the areas they are in."""

from collections import defaultdict

import pytest

from uk_open_data.areas import (
    CODES_YEAR,
    bring_forward,
    code_changes,
    current_code,
    local_authorities,
    local_authority_lookup,
)
from uk_open_data.geo._catalog import find_services


@pytest.mark.parametrize(
    ("given", "today"),
    [
        # Barnsley and Sheffield took new codes on 1 April 2025.
        ("E08000016", "E08000038"),
        ("E08000019", "E08000039"),
        # Taunton Deane became Somerset West and Taunton in 2019, then Somerset.
        ("E07000190", "E06000066"),
        (" e08000019 ", "E08000039"),
        ("E08000039", "E08000039"),
        # A county, and a name, are not council codes the table changes.
        ("E10000014", "E10000014"),
        ("Sheffield", "Sheffield"),
    ],
)
def test_a_changed_code_becomes_todays(given: str, today: str) -> None:
    assert current_code(given) == today


def test_merged_councils_add_up_when_brought_forward() -> None:
    # Allerdale, Carlisle and Copeland became Cumberland on 1 April 2023.
    counts = {"E07000026": 10, "E07000028": 20, "E07000029": 5, "E09000023": 7}

    assert bring_forward(counts) == {"E06000063": 35.0, "E09000023": 7.0}
    # Sheffield given under its code before April 2025 and today's counts once.
    assert bring_forward({"E08000019": 100, "E08000039": 100}) == {"E08000039": 100.0}


def test_every_change_ends_at_a_code_in_use_today() -> None:
    councils = local_authorities()
    retired = [change.old_code for change in code_changes()]

    assert len(councils) == 361
    assert len(retired) == len(set(retired))
    assert not set(retired) & set(councils)
    assert all(current_code(code) in councils for code in retired)


@pytest.mark.parametrize("outline", ["BUC", "BSC", "BGC"])
def test_the_maps_have_outlines_for_todays_codes(outline: str) -> None:
    assert find_services("LAD", str(CODES_YEAR), coverage="UK", boundary_type=outline)


@pytest.mark.parametrize(
    "to", ["county", "community_safety_partnership", "police_force_area"]
)
def test_shares_add_up_for_each_council_and_each_area(to: str) -> None:
    by_council: dict[str, float] = defaultdict(float)
    by_area: dict[str, float] = defaultdict(float)
    for part in local_authority_lookup(to):
        by_council[part.lad_code] += part.share_of_lad
        by_area[part.area_code] += part.share_of_area

    # Every council of England and Wales, by today's codes.
    assert len(by_council) == 318
    assert all(share == pytest.approx(1) for share in by_council.values())
    assert all(share == pytest.approx(1) for share in by_area.values())


def test_each_council_is_in_one_county_and_one_force() -> None:
    counties = local_authority_lookup("county")
    forces = local_authority_lookup("police_force_area")

    for parts in (counties, forces):
        assert len(parts) == len({part.lad_code for part in parts})
        assert all(part.share_of_lad == 1 for part in parts)
    # England's 153 upper-tier councils and Wales's 22, and the 43 forces.
    assert len({part.area_code for part in counties}) == 175
    assert len({part.area_code for part in forces}) == 43
    cambridge = [
        (part.area_code, part.area_name)
        for part in (*counties, *forces)
        if part.lad_code == "E07000008"
    ]
    assert cambridge == [
        ("E10000003", "Cambridgeshire"),
        ("E23000023", "Cambridgeshire"),
    ]


def test_councils_are_looked_up_in_their_combined_authority() -> None:
    parts = local_authority_lookup("combined_authority")
    greater_manchester = sorted(
        part.lad_code for part in parts if part.area_name == "Greater Manchester"
    )

    # Its ten metropolitan boroughs, as the old county had.
    assert greater_manchester == [
        "E08000001",
        "E08000002",
        "E08000003",
        "E08000004",
        "E08000005",
        "E08000006",
        "E08000007",
        "E08000008",
        "E08000009",
        "E08000010",
    ]
    assert all(part.share_of_lad == 1 for part in parts)
    # Most councils are in none, Lewisham among them.
    assert "E09000023" not in {part.lad_code for part in parts}


def test_councils_are_looked_up_in_their_region() -> None:
    parts = local_authority_lookup("region")
    english = [code for code in local_authorities() if code.startswith("E")]
    north_east = sorted(
        part.lad_code for part in parts if part.area_name == "North East"
    )

    # Each English council is in one of England's nine regions; Wales has none.
    assert sorted(part.lad_code for part in parts) == sorted(english)
    assert len({part.area_code for part in parts}) == 9
    assert north_east == [
        "E06000001",  # Hartlepool
        "E06000002",  # Middlesbrough
        "E06000003",  # Redcar and Cleveland
        "E06000004",  # Stockton-on-Tees
        "E06000005",  # Darlington
        "E06000047",  # County Durham
        "E06000057",  # Northumberland
        "E08000021",  # Newcastle upon Tyne
        "E08000022",  # North Tyneside
        "E08000023",  # South Tyneside
        "E08000024",  # Sunderland
        "E08000037",  # Gateshead
    ]


def test_buckinghamshire_has_four_partnerships_and_dorset_is_split() -> None:
    parts = local_authority_lookup("community_safety_partnership")
    buckinghamshire = [part for part in parts if part.lad_code == "E06000060"]
    dorset = [part for part in parts if part.area_code == "E22000367"]

    # Its partnerships are its districts from before April 2020.
    assert [part.area_name for part in buckinghamshire] == [
        "Aylesbury Vale",
        "Chiltern",
        "South Bucks",
        "Wycombe",
    ]
    assert all(0 < part.share_of_lad < 1 for part in buckinghamshire)
    # Its residents at the 2021 Census, as ONS published them.
    assert sum(part.residents for part in buckinghamshire) == 553078
    # Dorset's partnership also covers Christchurch, now part of BCP.
    assert [part.lad_name for part in dorset] == [
        "Bournemouth, Christchurch and Poole",
        "Dorset",
    ]
    assert all(0 < part.share_of_area < 1 for part in dorset)
