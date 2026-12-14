"""Recording flags: the row and its ledger FLAG entry, always in the caller's transaction."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.checks.copy_rules import RULE_VERSION, Details
from app.checks.explain import explain
from app.db.enums import FlagSeverity
from app.db.models import Flag
from app.ledger.events import EventType
from app.ledger.service import SYSTEM_ACTOR, append
from app.repositories import flags as flags_repo


def flag_payload(flag: Flag) -> dict[str, object]:
    """Ledger FLAG payload (contract §14; no figures, no names, no free text)."""
    return {
        "flag_id": str(flag.id),
        "upload_id": str(flag.upload_id) if flag.upload_id is not None else None,
        "pu_id": flag.pu_id,
        "check_code": flag.check_code,
        "severity": flag.severity.value,
        "rule_version": flag.rule_version,
    }


async def record_flag(session: AsyncSession, flag: Flag) -> Flag:
    """Insert the flag and append its ledger FLAG entry (actor `system`)."""
    await flags_repo.add_flag(session, flag)
    await append(session, EventType.FLAG, SYSTEM_ACTOR, flag_payload(flag))
    return flag


async def add_unit_flag(
    session: AsyncSession,
    *,
    election_id: uuid.UUID,
    pu_id: str,
    check_code: str,
    severity: FlagSeverity,
    details: Details,
) -> Flag:
    """A unit-level flag (upload_id null) explained by its template, plus ledger FLAG."""
    text = explain(check_code, details)
    return await record_flag(
        session,
        Flag(
            election_id=election_id,
            pu_id=pu_id,
            upload_id=None,
            check_code=check_code,
            rule_version=RULE_VERSION,
            severity=severity,
            details=dict(details),
            explanation=text.explanation,
            benign_causes=list(text.benign_causes),
        ),
    )
