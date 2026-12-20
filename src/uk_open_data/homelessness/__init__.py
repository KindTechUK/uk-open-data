"""
KindTech homelessness package

Loads statutory homelessness figures for each council: MHCLG's for England,
the households owed a homelessness duty and those in temporary accommodation,
and the Welsh Government's for Wales, the households helped under each duty
of the Housing (Wales) Act 2014.
"""

from . import api, wales
from .api import load_homelessness
from .wales import load_homelessness_wales

__all__ = ["clear_cache", "load_homelessness", "load_homelessness_wales"]


def clear_cache() -> None:
    """Forget England's and Wales's figures fetched earlier, to fetch them again."""
    api.clear_cache()
    wales.clear_cache()
