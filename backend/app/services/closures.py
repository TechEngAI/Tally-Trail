"""Closing a unit and confirming or disputing its closure (BE-14, contract §9).

Close (INEC officer of the unit), in order:
1. source INEC                               -> FORBIDDEN
2. election phase POLLING or CLOSED          -> ELECTION_NOT_ACTIVE
3. the caller's active assignment            -> NOT_ASSIGNED
4. unit_closures row locked; closed/revealed -> UNIT_ALREADY_CLOSED
5. closed_by, closed_at; ledger UNIT_CLOSED; reveal (UNIT_REVEALED, COMPARE_UNIT)

Confirm or dispute (PARTY or OBSERVER officer of the unit), before or after closure:
1. source PARTY or OBSERVER -> FORBIDDEN; no current election -> ELECTION_NOT_ACTIVE
2. assignment -> NOT_ASSIGNED; DISPUTE needs a note (>= 10 non-space chars) -> VALIDATION_FAILED
3. one response per person and unit -> ALREADY_RESPONDED
4. ledger CLOSURE_CONFIRMED / CLOSURE_DISPUTED; a DISPUTE adds flag CLOSURE_DISPUTED
"""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ErrorCode
from app.core.time import utcnow
from app.db.enums import FlagSeverity, SourceRole
from app.db.models import Election
from app.ledger.events import EventType
from app.ledger.service import append
from app.repositories import closures as closures_repo
from app.services import elections as elections_service
from app.services import flags as flags_service
from app.services import reveal
from app.services.auth import Principal
from app.services.election_phase import ElectionPhase, election_phase
from app.services.scope import require_assignment, require_source
from app.worker.kinds import JobKind
from app.worker.queue import enqueue

Verdict = Literal["CONFIRM", "DISPUTE"]

CLOSE_PHASES = frozenset({ElectionPhase.POLLING, ElectionPhase.CLOSED})
CLOSURE_DISPUTED = "CLOSURE_DISPUTED"
MIN_DISPUTE_NOTE = 10
VALIDATION_MESSAGE = "The request is not valid."


@dataclass(frozen=True)
class CloseResult:
    pu_id: str
    closed_at: datetime
    closed_by: str
    revealed_at: datetime


@dataclass(frozen=True)
class ConfirmationResult:
    pu_id: str
    verdict: Verdict
    created_at: datetime


def _not_active(message: str) -> AppError:
    return AppError(ErrorCode.ELECTION_NOT_ACTIVE, message)


async def _current_election(session: AsyncSession) -> Election:
    election = await elections_service.get_current(session)
    if election is None:
        raise _not_active("There is no current election.")
    return election


def check_dispute_note(verdict: Verdict, note: str | None) -> None:
    """A DISPUTE must explain itself: at least 10 non-space characters. Raises VALIDATION_FAILED."""
    if verdict != "DISPUTE":
        return
    if note is None or len(re.sub(r"\s", "", note)) < MIN_DISPUTE_NOTE:
        raise AppError(
            ErrorCode.VALIDATION_FAILED,
            VALIDATION_MESSAGE,
            details=[
                {
                    "field": "note",
                    "issue": f"required for DISPUTE (at least {MIN_DISPUTE_NOTE} characters)",
                }
            ],
        )


async def close_unit(session: AsyncSession, principal: Principal, pu_id: str) -> CloseResult:
    """Close and reveal the unit. Raises FORBIDDEN, ELECTION_NOT_ACTIVE, NOT_ASSIGNED,
    UNIT_ALREADY_CLOSED."""
    require_source(principal, {SourceRole.INEC})
    async with session.begin():
        election = await _current_election(session)
        if election_phase(election, utcnow()) not in CLOSE_PHASES:
            raise _not_active("A unit can be closed only once polls have opened.")
        await require_assignment(session, principal, pu_id, election.id)
        closure = await closures_repo.lock_closure(session, election.id, pu_id)
        if closure.closed_at is not None or closure.revealed_at is not None:
            raise AppError(ErrorCode.UNIT_ALREADY_CLOSED, "This unit is already closed.")
        closure.closed_by = principal.user_id
        closure.closed_at = utcnow()
        await session.flush()
        await append(session, EventType.UNIT_CLOSED, principal.pseudonym, {"pu_id": pu_id})
        await reveal.reveal(session, election.id, pu_id, auto=False, actor=principal.pseudonym)
        assert closure.revealed_at is not None  # noqa: S101 (set by reveal just above)
        return CloseResult(pu_id, closure.closed_at, principal.pseudonym, closure.revealed_at)


async def respond(
    session: AsyncSession, principal: Principal, pu_id: str, verdict: Verdict, note: str | None
) -> ConfirmationResult:
    """Record a CONFIRM or DISPUTE of the unit's closure. Raises FORBIDDEN, ELECTION_NOT_ACTIVE,
    NOT_ASSIGNED, VALIDATION_FAILED, ALREADY_RESPONDED."""
    require_source(principal, {SourceRole.PARTY, SourceRole.OBSERVER})
    async with session.begin():
        election = await _current_election(session)
        await require_assignment(session, principal, pu_id, election.id)
        check_dispute_note(verdict, note)
        closure = await closures_repo.get_closure(session, election.id, pu_id)
        created_at = await closures_repo.insert_confirmation(
            session,
            election_id=election.id,
            pu_id=pu_id,
            user_id=principal.user_id,
            verdict=verdict,
            note=note,
        )
        if created_at is None:
            raise AppError(ErrorCode.ALREADY_RESPONDED, "You have already responded for this unit.")
        event = EventType.CLOSURE_DISPUTED if verdict == "DISPUTE" else EventType.CLOSURE_CONFIRMED
        # The note is allowed in the ledger (contract §1.9); it never goes into the flag.
        payload: dict[str, object] = {"pu_id": pu_id, "verdict": verdict, "note": note}
        await append(session, event, principal.pseudonym, payload)
        if verdict == "DISPUTE":
            before_closure = closure is None or closure.closed_at is None
            await flags_service.add_unit_flag(
                session,
                election_id=election.id,
                pu_id=pu_id,
                check_code=CLOSURE_DISPUTED,
                severity=FlagSeverity.MEDIUM,
                details={"before_closure": before_closure},
            )
            if closure is not None and closure.revealed_at is not None:
                await enqueue(session, JobKind.COMPARE_UNIT, {"pu_id": pu_id}, dedupe=True)
        return ConfirmationResult(pu_id, verdict, created_at)
