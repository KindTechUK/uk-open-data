"""
KindTech education package

Loads the Department for Education's statistics through its statistics API:
pupil absence, attainment, special educational needs and more, for each
council and other areas in England.
"""

from .api import list_data_sets, list_publications, load_education

__all__ = ["list_data_sets", "list_publications", "load_education"]
