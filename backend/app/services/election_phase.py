"""Election phase (contract §2.3), pure. Every later task asks this which phase applies.

BEFORE_FREEZE (now < freeze) -> FROZEN (freeze <= now < open) -> POLLING (open <= now < close)
-> CLOSED (now >= close). A boundary instant belongs to the later phase.
"""

from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol


class ElectionPhase(StrEnum):
    BEFORE_FREEZE = "BEFORE_FREEZE"
    FROZEN = "FROZEN"
    POLLING = "POLLING"
    CLOSED = "CLOSED"


class ElectionTimes(Protocol):
    """Anything with the election's times (the ORM Election satisfies it)."""

    @property
    def roster_freeze_at(self) -> datetime: ...

    @property
    def polls_open_at(self) -> datetime: ...

    @property
    def polls_close_at(self) -> datetime: ...

    @property
    def auto_reveal_after(self) -> timedelta: ...


def election_phase(election: ElectionTimes, now: datetime) -> ElectionPhase:
    """The phase at `now`; boundary instants go to the later phase."""
    if now < election.roster_freeze_at:
        return ElectionPhase.BEFORE_FREEZE
    if now < election.polls_open_at:
        return ElectionPhase.FROZEN
    if now < election.polls_close_at:
        return ElectionPhase.POLLING
    return ElectionPhase.CLOSED


def auto_reveal_at(election: ElectionTimes) -> datetime:
    """When unrevealed units are revealed automatically: polls_close_at + auto_reveal_after."""
    return election.polls_close_at + election.auto_reveal_after
