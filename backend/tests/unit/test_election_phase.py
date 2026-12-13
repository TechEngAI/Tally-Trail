from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest

from app.core.errors import AppError
from app.services.election_phase import ElectionPhase, auto_reveal_at, election_phase
from app.services.elections import ElectionPatch, ElectionValues, diff, merge_patch, validate_order

FREEZE = datetime(2026, 12, 12, 7, 30, tzinfo=UTC)
OPEN = datetime(2026, 12, 14, 7, 30, tzinfo=UTC)
CLOSE = datetime(2026, 12, 14, 13, 30, tzinfo=UTC)
TICK = timedelta(microseconds=1)


@dataclass(frozen=True)
class Times:
    roster_freeze_at: datetime = FREEZE
    polls_open_at: datetime = OPEN
    polls_close_at: datetime = CLOSE
    auto_reveal_after: timedelta = timedelta(hours=24)


@pytest.mark.parametrize(
    ("now", "phase"),
    [
        (FREEZE - TICK, ElectionPhase.BEFORE_FREEZE),
        (FREEZE, ElectionPhase.FROZEN),
        (OPEN - TICK, ElectionPhase.FROZEN),
        (OPEN, ElectionPhase.POLLING),
        (CLOSE - TICK, ElectionPhase.POLLING),
        (CLOSE, ElectionPhase.CLOSED),
        (CLOSE + timedelta(days=30), ElectionPhase.CLOSED),
    ],
)
def test_phase_boundaries(now: datetime, phase: ElectionPhase) -> None:
    assert election_phase(Times(), now) == phase


def test_auto_reveal_at() -> None:
    assert auto_reveal_at(Times()) == datetime(2026, 12, 15, 13, 30, tzinfo=UTC)
    assert auto_reveal_at(Times(auto_reveal_after=timedelta(hours=1))) == CLOSE + timedelta(hours=1)


VALUES = ElectionValues("Demo", OPEN, CLOSE, FREEZE, 24)


@pytest.mark.parametrize(
    ("values", "field"),
    [
        (ElectionValues("Demo", OPEN, OPEN, FREEZE, 24), "polls_close_at"),
        (ElectionValues("Demo", OPEN, OPEN - TICK, FREEZE, 24), "polls_close_at"),
        (ElectionValues("Demo", OPEN, CLOSE, OPEN, 24), "roster_freeze_at"),
    ],
)
def test_validate_order_names_the_field(values: ElectionValues, field: str) -> None:
    with pytest.raises(AppError) as excinfo:
        validate_order(values)
    details = excinfo.value.details
    assert details is not None and len(details) == 1
    assert details[0]["field"] == field


def test_merge_patch_reset_freeze_uses_merged_open() -> None:
    new_open = OPEN + timedelta(days=1)
    merged = merge_patch(
        VALUES, ElectionPatch({"polls_open_at": new_open, "roster_freeze_at": None})
    )
    assert merged.roster_freeze_at == new_open - timedelta(hours=48)
    assert merged.polls_close_at == CLOSE


def test_merge_patch_rejects_null_for_required_fields() -> None:
    with pytest.raises(AppError) as excinfo:
        merge_patch(VALUES, ElectionPatch({"name": None}))
    assert excinfo.value.details == [{"field": "name", "issue": "may not be null"}]


def test_diff_lists_only_changes_with_iso_times() -> None:
    merged = merge_patch(VALUES, ElectionPatch({"polls_close_at": CLOSE + timedelta(hours=1)}))
    assert diff(VALUES, merged) == {
        "polls_close_at": {
            "old": "2026-12-14T13:30:00.000000Z",
            "new": "2026-12-14T14:30:00.000000Z",
        }
    }
    assert diff(VALUES, merge_patch(VALUES, ElectionPatch({"name": "Demo"}))) == {}
