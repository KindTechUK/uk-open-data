"""
KindTech crime package

Loads police recorded crime for each community safety partnership in England
and Wales, as ONS publishes it each quarter: the offences of each kind.
"""

from .api import clear_cache, load_crime

__all__ = ["clear_cache", "load_crime"]
