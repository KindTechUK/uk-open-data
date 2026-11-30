"""
KindTech areas package

Brings council codes from any year to today's, so figures from sources made in
different years line up. See :mod:`uk_open_data.areas.api`.
"""

from .api import (
    CODES_YEAR,
    CodeChange,
    bring_forward,
    code_changes,
    current_code,
    local_authorities,
    retired,
    todays_codes,
)

__all__ = [
    "CODES_YEAR",
    "CodeChange",
    "bring_forward",
    "code_changes",
    "current_code",
    "local_authorities",
    "retired",
    "todays_codes",
]
