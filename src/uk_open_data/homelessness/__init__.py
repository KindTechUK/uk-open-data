"""
KindTech homelessness package

Loads statutory homelessness figures for each council: MHCLG's for England,
the households owed a homelessness duty and those in temporary accommodation,
and the Welsh Government's for Wales, the households helped under each duty
of the Housing (Wales) Act 2014.
"""

from .api import clear_cache, load_homelessness
from .wales import clear_cache as clear_wales_cache
from .wales import load_homelessness_wales

__all__ = [
    "clear_cache",
    "clear_wales_cache",
    "load_homelessness",
    "load_homelessness_wales",
]
