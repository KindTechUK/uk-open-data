"""
KindTech fuel poverty package

Loads DESNZ's sub-regional fuel poverty statistics for each council in England:
the households there, and those in fuel poverty.
"""

from .api import clear_cache, load_fuel_poverty

__all__ = ["clear_cache", "load_fuel_poverty"]
