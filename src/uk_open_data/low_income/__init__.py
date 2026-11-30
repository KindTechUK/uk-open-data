"""
KindTech low income package

Loads DWP's children in low income families local area statistics for each
council in the United Kingdom: the children under 16 in families on relative
low income, before housing costs and after them.
"""

from .api import clear_cache, load_low_income

__all__ = ["clear_cache", "load_low_income"]
