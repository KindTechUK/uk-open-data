"""
KindTech areas package

Brings council codes from any year to today's, so figures from sources made in
different years line up, and says which county, community safety partnership
and police force area each council is in. See :mod:`uk_open_data.areas.api`.
"""

from .api import (
    AREA_KINDS,
    CODES_YEAR,
    CodeChange,
    CouncilPart,
    bring_forward,
    code_changes,
    current_code,
    local_authorities,
    local_authority_lookup,
    retired,
    todays_codes,
)

__all__ = [
    "AREA_KINDS",
    "CODES_YEAR",
    "CodeChange",
    "CouncilPart",
    "bring_forward",
    "code_changes",
    "current_code",
    "local_authorities",
    "local_authority_lookup",
    "retired",
    "todays_codes",
]
