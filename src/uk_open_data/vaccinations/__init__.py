"""
KindTech vaccinations package

Loads UKHSA's yearly childhood vaccination (COVER) statistics for each
upper-tier council in England: the children who reached each age, and those
vaccinated with each vaccine by then.
"""

from .api import clear_cache, load_vaccinations

__all__ = ["clear_cache", "load_vaccinations"]
