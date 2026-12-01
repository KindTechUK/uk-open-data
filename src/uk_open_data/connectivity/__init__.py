"""
KindTech connectivity package

Loads the Department for Transport's transport connectivity metric: how
easily people in each neighbourhood of England and Wales can reach the places
they need, by walking, cycling, public transport and driving.
"""

from .api import (
    connectivity_path,
    download_connectivity,
    kept_connectivity_note,
    load_connectivity,
)

__all__ = [
    "connectivity_path",
    "download_connectivity",
    "kept_connectivity_note",
    "load_connectivity",
]
