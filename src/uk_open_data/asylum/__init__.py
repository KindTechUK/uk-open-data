"""
KindTech asylum package

Loads the Home Office's figures for people seeking asylum who are in receipt
of its support, by council.
"""

from .api import clear_cache, load_asylum_support

__all__ = ["clear_cache", "load_asylum_support"]
