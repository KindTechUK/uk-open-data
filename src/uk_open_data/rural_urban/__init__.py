"""
KindTech rural-urban package

Loads the Office for National Statistics' Rural Urban Classification (2021):
whether each neighbourhood of England and Wales is urban, larger rural or
smaller rural, and nearer to or further from a major town or city.
"""

from .api import (
    download_rural_urban,
    kept_rural_urban_note,
    load_rural_urban,
    rural_urban_path,
)

__all__ = [
    "download_rural_urban",
    "kept_rural_urban_note",
    "load_rural_urban",
    "rural_urban_path",
]
