"""
KindTech connectivity package

Loads the Department for Transport's transport connectivity metric: how
easily people in each neighbourhood of England and Wales can reach the places
they need, by walking, cycling, public transport and driving.
"""

from .api import download_connectivity, load_connectivity

__all__ = ["download_connectivity", "load_connectivity"]
