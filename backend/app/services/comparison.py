"""The COMPARE_UNIT job (BE-15): compare a revealed unit's copies, flag, and store its status.

Runs in the job's one transaction. Idempotent: a unit flag is added only when no flag of the
same code for the unit has identical details (canonical JSON), and the unit_summaries row is
rebuilt in place (a derived cache: no ledger entry, CLAUDE.md §8).

While any upload of the unit is still QUEUED or PROCESSING the job raises
PendingExtractionError, so the queue retries it (10 s, then 60 s). After the last attempt the
failure hook compares what exists and logs that copies were still pending.
"""

import logging
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.checks.compare import COMPARED_FIELDS, Copy, Role, compare, unit_findings
from app.checks.copy_rules import Details
from app.checks.status import unit_status
from app.core.canonical import canonical_json
from app.core.time import utcnow
from app.db.enums import FlagSeverity, UploadStatus
from app.db.models import Flag, Upload
from app.repositories import comparison as comparison_repo
from app.services import elections as elections_service
from app.services import flags as flags_service
from app.services import reveal
from app.worker.queue import PermanentJobError

logger = logging.getLogger("tallytrail.compare")

PENDING = frozenset({UploadStatus.QUEUED, UploadStatus.PROCESSING})


class PendingExtractionError(Exception):
    """An upload of the unit is still being extracted: the queue retries the comparison."""


def parse_pu_id(payload: dict[str, Any]) -> str:
    pu_id = payload.get("pu_id")
    if not isinstance(pu_id, str) or not pu_id:
        raise PermanentJobError("payload has no valid pu_id")
    return pu_id


def as_copy(upload: Upload, values: dict[str, int]) -> Copy:
    role: Role = upload.source.value  # SourceRole values are exactly the Role literals
    return Copy(
        upload_id=upload.id,
        role=role,
        org_id=upload.org_id,
        received_at=upload.server_received_at,
        is_late=upload.is_late,
        values=values,
    )


async def _add_if_new(
    session: AsyncSession,
    election_id: uuid.UUID,
    pu_id: str,
    code: str,
    severity: FlagSeverity,
    details: Details,
) -> Flag | None:
    existing = await comparison_repo.unit_flags(session, election_id, pu_id, code)
    wanted = canonical_json(details)
    if any(canonical_json(flag.details) == wanted for flag in existing):
        return None
    return await flags_service.add_unit_flag(
        session,
        election_id=election_id,
        pu_id=pu_id,
        check_code=code,
        severity=severity,
        details=details,
    )


async def compare_unit(
    session: AsyncSession, payload: dict[str, Any], *, allow_pending: bool = False
) -> list[Flag]:
    """Compare one revealed unit; return the new unit flags.

    Raises PendingExtractionError (retry) or PermanentJobError (bad payload).
    """
    pu_id = parse_pu_id(payload)
    election = await elections_service.get_current(session)
    if election is None or not await reveal.is_revealed(session, election.id, pu_id):
        return []  # nothing public to compare yet
    await comparison_repo.lock_unit(session, election.id, pu_id)

    uploads = await comparison_repo.unit_uploads(session, election.id, pu_id)
    pending = [u for u in uploads if u.status in PENDING]
    if pending and not allow_pending:
        raise PendingExtractionError(f"{len(pending)} upload(s) of {pu_id} still being extracted")
    if pending:
        logger.warning(
            "comparing %s with %d upload(s) still pending after the last retry", pu_id, len(pending)
        )

    extracted = [u for u in uploads if u.status == UploadStatus.EXTRACTED]
    finals = await comparison_repo.verified_finals(
        session, [u.id for u in extracted], COMPARED_FIELDS
    )
    result = compare([as_copy(u, finals[u.id]) for u in extracted])

    new_flags = []
    for code, severity, details in unit_findings(result):
        flag = await _add_if_new(session, election.id, pu_id, code, severity, details)
        if flag is not None:
            new_flags.append(flag)

    flag_count, high_count = await comparison_repo.flag_counts(session, election.id, pu_id)
    status = unit_status(True, high_count, result.roles_present, set(result.agreeing_roles))
    await comparison_repo.upsert_summary(
        session,
        election_id=election.id,
        pu_id=pu_id,
        status=status,
        witness_count=result.witness_count,
        agreeing_roles=list(result.agreeing_roles),
        flag_count=flag_count,
        computed_at=utcnow(),
    )
    return new_flags


async def compare_after_last_retry(
    session: AsyncSession, payload: dict[str, Any], error_class: str
) -> None:
    """Final-failure hook: if copies were still pending, compare what exists anyway."""
    if error_class != PendingExtractionError.__name__:
        return
    await compare_unit(session, payload, allow_pending=True)
