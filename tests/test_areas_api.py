"""Tests for today's council codes and the codes councils had before."""

import pytest

from uk_open_data.areas import (
    CODES_YEAR,
    bring_forward,
    code_changes,
    current_code,
    local_authorities,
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
