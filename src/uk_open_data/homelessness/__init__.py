"""
KindTech homelessness package

Loads MHCLG's statutory homelessness figures for each council in England: the
households owed a homelessness duty, and those in temporary accommodation.
"""

from .api import clear_cache, load_homelessness

__all__ = ["clear_cache", "load_homelessness"]
