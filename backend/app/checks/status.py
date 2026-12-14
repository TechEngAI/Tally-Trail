"""Unit status shown to the public (BE-15, spec "Unit status shown to the public"). Pure."""

from collections.abc import Set
from typing import Literal

UnitStatus = Literal[
    "OPEN", "CONSISTENT_OBSERVED", "CONSISTENT_NOT_OBSERVED", "DISCREPANCY", "SINGLE_SOURCE"
]


def unit_status(
    revealed: bool, high_flag_count: int, roles_present: Set[str], agreeing_roles: Set[str]
) -> UnitStatus:
    """The unit's status. `high_flag_count` counts HIGH flags on the unit and on its uploads;
    `roles_present` holds the witness roles (INEC, PARTY, OBSERVER) among extracted copies.

    OPEN is never stored. A revealed unit with no witness copy at all is SINGLE_SOURCE too:
    there is nothing to corroborate it.
    """
    if not revealed:
        return "OPEN"
    if high_flag_count > 0:
        return "DISCREPANCY"
    if len(roles_present) <= 1:
        return "SINGLE_SOURCE"
    if "OBSERVER" in agreeing_roles:
        return "CONSISTENT_OBSERVED"
    return "CONSISTENT_NOT_OBSERVED"
