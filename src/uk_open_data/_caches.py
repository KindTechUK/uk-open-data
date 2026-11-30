"""Figures held in memory, and one call that forgets them all.

A module that holds fetched or read figures in memory registers the function
that forgets them, so :func:`clear_caches` reaches it without being told.
"""

from __future__ import annotations

from collections.abc import Callable

_CLEARS: list[Callable[[], None]] = []


def register(clear: Callable[[], None]) -> Callable[[], None]:
    """Have :func:`clear_caches` call ``clear``. Use it as a decorator."""
    _CLEARS.append(clear)
    return clear


def clear_caches() -> None:
    """Forget every figure fetched or read in this process.

    Figures are fetched once and then held in memory, so a server answers
    later runs without the network. Call this to fetch them again.
    """
    for clear in _CLEARS:
        clear()
