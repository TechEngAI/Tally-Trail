"""The RUN_CHECKS job (BE-13): per-copy rules on one extracted upload, flags, ledger, next job.

Runs inside the job's one transaction (opened by the worker runner). Idempotent: a flag is added
only if its (upload_id, check_code) is not there yet, under an advisory lock, so a rerun adds
no flags and no ledger entries. Flags are immutable records (status stays OPEN).
"""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.checks.copy_rules import (
    VOTE_FIELDS,
    CopyContext,
    FieldView,
    Finding,
    NeighbourCopy,
    OtherImage,
    run_rules,
)
from app.checks.explain import explain_finding
from app.db.enums import UploadStatus
from app.db.models import Flag, PollingUnit, Upload
from app.ledger.events import EventType
from app.ledger.service import SYSTEM_ACTOR, append
from app.repositories import checks as checks_repo
from app.repositories import extractions as extractions_repo
from app.services.extraction import parse_upload_id
from app.worker.kinds import JobKind
from app.worker.queue import PermanentJobError, enqueue


async def _neighbour_copies(
    session: AsyncSession, upload: Upload, pu_id: str | None
) -> tuple[NeighbourCopy, ...]:
    if pu_id is None:
        return ()
    rows = await checks_repo.verified_votes(
        session,
        election_id=upload.election_id,
        org_id=upload.org_id,
        pu_id=pu_id,
        vote_fields=VOTE_FIELDS,
    )
    copies = []
    for row in rows:
        a, b, c, d, e = (row.votes[name] for name in VOTE_FIELDS)
        copies.append(NeighbourCopy(row.upload_id, row.pu_id, (a, b, c, d, e)))
    return tuple(copies)


async def load_context(session: AsyncSession, upload: Upload, unit: PollingUnit) -> CopyContext:
    """Everything the rules need about one upload, as plain values."""
    rows = await checks_repo.fields(session, upload.id)
    views = {
        row.field: FieldView(
            read1=row.read1_value,
            read2=row.read2_value,
            words=row.words_value,
            typed=row.typed_value,
            final=row.final_value,
            confidence=row.confidence,
            verified=row.verified,
        )
        for row in rows
    }
    previous, following = await checks_repo.ward_neighbours(session, unit)
    images = await checks_repo.other_unit_images(
        session, election_id=upload.election_id, pu_id=upload.pu_id
    )
    return CopyContext(
        upload_id=upload.id,
        pu_id=upload.pu_id,
        ward=unit.ward,
        registered_on_file=unit.registered_voters,
        fields=views,
        is_post_freeze=await checks_repo.is_post_freeze(session, upload.assignment_id),
        image_sha256=upload.image_sha256,
        image_phash=upload.image_phash,
        previous_copies=await _neighbour_copies(session, upload, previous),
        next_copies=await _neighbour_copies(session, upload, following),
        other_images=tuple(
            OtherImage(i.upload_id, i.pu_id, i.image_sha256, i.image_phash) for i in images
        ),
    )


def flag_payload(flag: Flag) -> dict[str, object]:
    """Ledger FLAG payload (contract §14; no figures, no names)."""
    return {
        "flag_id": str(flag.id),
        "upload_id": str(flag.upload_id),
        "pu_id": flag.pu_id,
        "check_code": flag.check_code,
        "severity": flag.severity.value,
        "rule_version": flag.rule_version,
    }


async def record_finding(session: AsyncSession, upload: Upload, finding: Finding) -> Flag | None:
    """Add the finding as a flag plus its ledger FLAG entry; None if that flag already exists."""
    await checks_repo.lock_flag_key(session, finding.upload_id, finding.check_code)
    if await checks_repo.flag_exists(session, finding.upload_id, finding.check_code):
        return None
    text = explain_finding(finding)
    flag = await checks_repo.add_flag(
        session,
        Flag(
            election_id=upload.election_id,
            pu_id=finding.pu_id,
            upload_id=finding.upload_id,
            check_code=finding.check_code,
            rule_version=finding.rule_version,
            severity=finding.severity,
            details=dict(finding.details),
            explanation=text.explanation,
            benign_causes=list(text.benign_causes),
        ),
    )
    await append(session, EventType.FLAG, SYSTEM_ACTOR, flag_payload(flag))
    return flag


async def run_checks(session: AsyncSession, payload: dict[str, Any]) -> list[Flag]:
    """Check one extracted upload; return the new flags. Raises PermanentJobError."""
    upload_id = parse_upload_id(payload)
    upload = await extractions_repo.lock_upload(session, upload_id)
    if upload is None:
        raise PermanentJobError("upload not found")
    if upload.status != UploadStatus.EXTRACTED:
        return []  # nothing extracted to check
    unit = await checks_repo.unit(session, upload.pu_id)
    if unit is None:
        raise PermanentJobError("polling unit not found")

    context = await load_context(session, upload, unit)
    new_flags = []
    for finding in run_rules(context):
        flag = await record_finding(session, upload, finding)
        if flag is not None:
            new_flags.append(flag)

    # A revealed unit is compared again (late upload, or a new flag on a neighbour's copy).
    units = {upload.pu_id} | {flag.pu_id for flag in new_flags}
    for pu_id in sorted(units):
        if await checks_repo.is_revealed(session, upload.election_id, pu_id):
            await enqueue(session, JobKind.COMPARE_UNIT, {"pu_id": pu_id}, dedupe=True)
    return new_flags
