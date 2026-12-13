"""The election: read the current one, create it, update it (contract §6)."""

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ErrorCode
from app.core.time import to_iso, utcnow
from app.db.models import Election
from app.ledger import EventType
from app.ledger import append as ledger_append
from app.repositories import elections as elections_repo
from app.schemas.election import ElectionOut
from app.services.auth import Principal
from app.services.election_phase import ElectionPhase, election_phase

DEFAULT_FREEZE_BEFORE_OPEN = timedelta(hours=48)
TIME_FIELDS = ("polls_open_at", "polls_close_at", "roster_freeze_at")
LOCKED_PHASES = frozenset({ElectionPhase.POLLING, ElectionPhase.CLOSED})
NOT_FOUND_MESSAGE = "No election exists."


@dataclass(frozen=True)
class ElectionValues:
    name: str
    polls_open_at: datetime
    polls_close_at: datetime
    roster_freeze_at: datetime
    auto_reveal_after_hours: int


@dataclass(frozen=True)
class ElectionPatch:
    """Fields explicitly sent. A missing key means unchanged; roster_freeze_at=None means reset."""

    values: dict[str, object] = field(default_factory=dict)


def _validation(field_name: str, issue: str) -> AppError:
    return AppError(
        ErrorCode.VALIDATION_FAILED,
        "The request failed validation.",
        details=[{"field": field_name, "issue": issue}],
    )


def reveal_hours(election: Election) -> int:
    """auto_reveal_after as whole hours."""
    return int(election.auto_reveal_after.total_seconds() // 3600)


def validate_order(values: ElectionValues) -> None:
    """freeze < open < close. Raises VALIDATION_FAILED naming the field that breaks it."""
    if values.polls_close_at <= values.polls_open_at:
        raise _validation("polls_close_at", "must be after polls_open_at")
    if values.roster_freeze_at >= values.polls_open_at:
        raise _validation("roster_freeze_at", "must be before polls_open_at")


def _values_of(election: Election) -> ElectionValues:
    return ElectionValues(
        name=election.name,
        polls_open_at=election.polls_open_at,
        polls_close_at=election.polls_close_at,
        roster_freeze_at=election.roster_freeze_at,
        auto_reveal_after_hours=reveal_hours(election),
    )


def _json(value: object) -> object:
    return to_iso(value) if isinstance(value, datetime) else value


def to_schema(election: Election, now: datetime) -> ElectionOut:
    """The contract Election, with the phase at `now`."""
    return ElectionOut(
        id=election.id,
        name=election.name,
        polls_open_at=election.polls_open_at,
        polls_close_at=election.polls_close_at,
        roster_freeze_at=election.roster_freeze_at,
        auto_reveal_after_hours=reveal_hours(election),
        phase=election_phase(election, now),
    )


async def get_current(session: AsyncSession) -> Election | None:
    """The one election, if it exists (caller manages the transaction)."""
    return await elections_repo.get_current(session)


async def require_current(session: AsyncSession) -> Election:
    """The one election. Raises NOT_FOUND when none exists."""
    election = await elections_repo.get_current(session)
    if election is None:
        raise AppError(ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE)
    return election


async def current_election(session: AsyncSession) -> ElectionOut:
    """GET /elections/current. Raises NOT_FOUND."""
    async with session.begin():
        election = await require_current(session)
    return to_schema(election, utcnow())


async def create_election(
    session: AsyncSession,
    principal: Principal,
    name: str,
    polls_open_at: datetime,
    polls_close_at: datetime,
    roster_freeze_at: datetime | None,
    auto_reveal_after_hours: int,
) -> ElectionOut:
    """Create the only election. Raises VALIDATION_FAILED or CONFLICT (one already exists)."""
    values = ElectionValues(
        name=name,
        polls_open_at=polls_open_at,
        polls_close_at=polls_close_at,
        roster_freeze_at=roster_freeze_at or polls_open_at - DEFAULT_FREEZE_BEFORE_OPEN,
        auto_reveal_after_hours=auto_reveal_after_hours,
    )
    validate_order(values)
    async with session.begin():
        await elections_repo.lock_creation(session)
        if await elections_repo.get_current(session) is not None:
            raise AppError(ErrorCode.CONFLICT, "An election already exists.")
        election = Election(
            name=values.name,
            polls_open_at=values.polls_open_at,
            polls_close_at=values.polls_close_at,
            roster_freeze_at=values.roster_freeze_at,
            auto_reveal_after=timedelta(hours=values.auto_reveal_after_hours),
        )
        await elections_repo.add(session, election)
        await ledger_append(
            session,
            EventType.ELECTION_CREATED,
            principal.pseudonym,
            {
                "election_id": str(election.id),
                "name": values.name,
                "polls_open_at": to_iso(values.polls_open_at),
                "polls_close_at": to_iso(values.polls_close_at),
                "roster_freeze_at": to_iso(values.roster_freeze_at),
                "auto_reveal_after_hours": values.auto_reveal_after_hours,
            },
        )
    return to_schema(election, utcnow())


def merge_patch(current: ElectionValues, patch: ElectionPatch) -> ElectionValues:
    """Apply a patch to the current values (pure). Raises VALIDATION_FAILED for a null that is
    not allowed. roster_freeze_at: null resets to polls_open_at - 48 h (of the merged open)."""
    sent = patch.values
    for name in ("name", "polls_open_at", "polls_close_at", "auto_reveal_after_hours"):
        if name in sent and sent[name] is None:
            raise _validation(name, "may not be null")
    polls_open_at = sent.get("polls_open_at", current.polls_open_at)
    assert isinstance(polls_open_at, datetime)  # noqa: S101 (checked above / schema-typed)
    if "roster_freeze_at" in sent:
        freeze = sent["roster_freeze_at"]
        roster_freeze_at = (
            freeze if freeze is not None else polls_open_at - DEFAULT_FREEZE_BEFORE_OPEN
        )
    else:
        roster_freeze_at = current.roster_freeze_at
    merged = {
        "name": sent.get("name", current.name),
        "polls_open_at": polls_open_at,
        "polls_close_at": sent.get("polls_close_at", current.polls_close_at),
        "roster_freeze_at": roster_freeze_at,
        "auto_reveal_after_hours": sent.get(
            "auto_reveal_after_hours", current.auto_reveal_after_hours
        ),
    }
    return ElectionValues(**merged)  # type: ignore[arg-type]  # values typed by the schema


def diff(old: ElectionValues, new: ElectionValues) -> dict[str, dict[str, object]]:
    """{field: {"old", "new"}} for every field that changed, JSON-ready (times via to_iso)."""
    changes: dict[str, dict[str, object]] = {}
    for name in ("name", *TIME_FIELDS, "auto_reveal_after_hours"):
        before, after = getattr(old, name), getattr(new, name)
        if before != after:
            changes[name] = {"old": _json(before), "new": _json(after)}
    return changes


async def update_election(
    session: AsyncSession, principal: Principal, election_id: uuid.UUID, patch: ElectionPatch
) -> ElectionOut:
    """Update the election. Raises NOT_FOUND, VALIDATION_FAILED or ELECTION_NOT_ACTIVE (times
    or reveal delay changed once polling has started). No change → no ledger entry."""
    async with session.begin():
        election = await elections_repo.get_for_update(session, election_id)
        if election is None:
            raise AppError(ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE)
        now = utcnow()
        current = _values_of(election)
        merged = merge_patch(current, patch)
        changes = diff(current, merged)
        timing_changed = any(name != "name" for name in changes)
        if timing_changed and election_phase(election, now) in LOCKED_PHASES:
            raise AppError(
                ErrorCode.ELECTION_NOT_ACTIVE,
                "Election times cannot change once polling has started.",
            )
        if changes:
            validate_order(merged)
            election.name = merged.name
            election.polls_open_at = merged.polls_open_at
            election.polls_close_at = merged.polls_close_at
            election.roster_freeze_at = merged.roster_freeze_at
            election.auto_reveal_after = timedelta(hours=merged.auto_reveal_after_hours)
            await session.flush()
            await ledger_append(
                session,
                EventType.ELECTION_UPDATED,
                principal.pseudonym,
                {"election_id": str(election.id), "changes": changes},
            )
    return to_schema(election, utcnow())
