"""BE-13: the RUN_CHECKS job on real rows (symmetry, idempotency, ledger, GET flags, next job)."""

import secrets
import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.time import utcnow
from app.db.enums import OrgType, SourceRole, UploadStatus, UserRole
from app.db.models import (
    Election,
    Flag,
    Job,
    LedgerEntry,
    Organization,
    PollingUnit,
    UnitClosure,
    Upload,
    UploadField,
)
from app.services import storage
from app.services.checks import run_checks
from app.worker import registry
from app.worker.handlers import run_checks as run_checks_handler
from app.worker.kinds import JobKind
from app.worker.queue import enqueue
from app.worker.runner import Runner
from tests.db import get_sessionmaker
from tests.factories import make_assignment, make_device, make_election, make_org, make_user
from tests.integration.test_uploads import make_officer, upload_ok

# SIM-00001 and SIM-00002 are consecutive units in the same ward (Benue L1-W1).
FIRST, SECOND = "SIM-00001", "SIM-00002"
FAR = "SIM-00500"
VOTES = (63, 71, 69, 30, 59)
CLEAN = {"accredited": 300, "rejected": 8, "total_valid": 292, "total_cast": 300}
PHASH = "f0f0f0f0f0f0f0f0"
FLAG_KEYS = {
    "id",
    "pu_id",
    "upload_id",
    "check_code",
    "rule_version",
    "severity",
    "status",
    "explanation",
    "benign_causes",
    "details",
    "created_at",
}


@pytest.fixture(autouse=True)
def run_checks_registered() -> None:
    if registry.get(JobKind.RUN_CHECKS) is None:
        registry.register(JobKind.RUN_CHECKS)(run_checks_handler.run_checks)


@dataclass
class Copy:
    upload_id: uuid.UUID
    pu_id: str


async def seed_copy(
    org: Organization,
    election: Election,
    pu_id: str,
    *,
    votes: tuple[int, ...] = VOTES,
    figures: dict[str, int] | None = None,
    phash: str | None = None,
    sha: str | None = None,
    is_post_freeze: bool = False,
    status: UploadStatus = UploadStatus.EXTRACTED,
    source: SourceRole | None = None,
    is_late: bool = False,
) -> Copy:
    """An extracted upload with every field verified (final = the given value)."""
    officer = await make_user(org, UserRole.OFFICER)
    assignment = await make_assignment(officer, pu_id, election, is_post_freeze=is_post_freeze)
    device = await make_device(officer)
    upload_id = uuid.uuid4()
    values = {
        "pu_code": int(pu_id.removeprefix("SIM-")),
        **dict(zip(("votes_A", "votes_B", "votes_C", "votes_D", "votes_E"), votes, strict=True)),
        **CLEAN,
        **(figures or {}),
    }
    async with get_sessionmaker()() as session, session.begin():
        session.add(
            Upload(
                id=upload_id,
                election_id=election.id,
                assignment_id=assignment.id,
                pu_id=pu_id,
                org_id=org.id,
                source=source or SourceRole(org.type.value),  # INEC, PARTY or OBSERVER
                is_late=is_late,
                uploader_id=officer.id,
                device_id=device.id,
                client_capture_id=uuid.uuid4(),
                image_path=storage.image_key(election.id, pu_id, upload_id, "image/jpeg"),
                image_content_type="image/jpeg",
                image_sha256=sha or secrets.token_hex(32),
                image_phash=phash or secrets.token_hex(8),  # unrelated images by default
                device_signature="test",
                typed_pu_code=pu_id,
                typed_accredited=values["accredited"],
                typed_total_valid=values["total_valid"],
                typed_rejected=values["rejected"],
                typed_total_cast=values["total_cast"],
                status=status,
            )
        )
        await session.flush()
        typed = {"pu_code", "accredited", "total_valid", "rejected", "total_cast"}
        session.add_all(
            UploadField(
                upload_id=upload_id,
                field=name,
                read1_value=value,
                read2_value=value,
                words_value=None,
                typed_value=value if name in typed else None,
                final_value=value,
                confidence="HIGH",
                verified=True,
            )
            for name, value in values.items()
        )
    return Copy(upload_id, pu_id)


async def check(copy: Copy) -> list[Flag]:
    async with get_sessionmaker()() as session, session.begin():
        return await run_checks(session, {"upload_id": str(copy.upload_id)})


async def flags() -> list[Flag]:
    async with get_sessionmaker()() as session:
        rows = await session.scalars(select(Flag).order_by(Flag.pu_id, Flag.check_code))
        return list(rows)


async def flag_entries() -> list[LedgerEntry]:
    async with get_sessionmaker()() as session:
        rows = await session.scalars(
            select(LedgerEntry).where(LedgerEntry.event_type == "FLAG").order_by(LedgerEntry.seq)
        )
        return list(rows)


async def jobs(kind: JobKind) -> list[Job]:
    async with get_sessionmaker()() as session:
        rows = await session.scalars(select(Job).where(Job.kind == kind.value).order_by(Job.id))
        return list(rows)


def codes(found: list[Flag]) -> list[tuple[str, str, uuid.UUID | None]]:
    return [(f.pu_id, f.check_code, f.upload_id) for f in found]


@pytest.fixture
async def election() -> Election:
    return await make_election(phase="POLLING")


@pytest.fixture
async def org() -> Organization:
    return await make_org(OrgType.PARTY)


# --- DUPLICATE_OF_NEIGHBOUR ----------------------------------------------------------------------


@pytest.mark.parametrize("earlier_first", [True, False], ids=["earlier_first", "later_first"])
async def test_duplicate_flags_later_unit_regardless_of_upload_order(
    org: Organization, election: Election, earlier_first: bool
) -> None:
    if earlier_first:
        first = await seed_copy(org, election, FIRST)
        await check(first)
        second = await seed_copy(org, election, SECOND)
        await check(second)
    else:
        second = await seed_copy(org, election, SECOND)
        await check(second)
        first = await seed_copy(org, election, FIRST)
        await check(first)

    found = await flags()
    assert codes(found) == [(SECOND, "DUPLICATE_OF_NEIGHBOUR", second.upload_id)]
    assert found[0].details == {"neighbour_pu_id": FIRST}
    assert found[0].severity == "MEDIUM"


async def test_duplicate_ignores_other_orgs(org: Organization, election: Election) -> None:
    other_org = await make_org(OrgType.OBSERVER)
    await check(await seed_copy(other_org, election, FIRST))
    await check(await seed_copy(org, election, SECOND))
    assert await flags() == []


async def test_duplicate_needs_verified_votes(org: Organization, election: Election) -> None:
    first = await seed_copy(org, election, FIRST)
    async with get_sessionmaker()() as session, session.begin():
        row = await session.get(UploadField, (first.upload_id, "votes_C"))
        assert row is not None
        row.final_value, row.verified = None, False
    await check(first)
    await check(await seed_copy(org, election, SECOND))
    assert await flags() == []


# --- IMAGE_REUSED --------------------------------------------------------------------------------


async def test_image_reused_flags_both_units(org: Organization, election: Election) -> None:
    other_org = await make_org(OrgType.OBSERVER)
    first = await seed_copy(org, election, FIRST, votes=(1, 2, 3, 4, 282), phash=PHASH)
    await check(first)
    reused = await seed_copy(other_org, election, FAR, phash="f0f0f0f0f0f0f0f3")
    await check(reused)

    found = await flags()
    assert codes(found) == [
        (FIRST, "IMAGE_REUSED", first.upload_id),
        (FAR, "IMAGE_REUSED", reused.upload_id),
    ]
    assert found[0].details == {"other_pu_id": FAR, "distance": 2}
    assert found[1].details == {"other_pu_id": FIRST, "distance": 2}
    # Checking the first copy again adds nothing.
    await check(first)
    assert len(await flags()) == 2


async def test_same_bytes_for_another_unit_is_image_reused(
    org: Organization, election: Election
) -> None:
    sha = secrets.token_hex(32)
    first = await seed_copy(org, election, FIRST, sha=sha, phash="0123456789abcdef")
    reused = await seed_copy(org, election, FAR, sha=sha, phash="fedcba9876543210")
    await check(reused)
    found = await flags()
    assert codes(found) == [
        (FIRST, "IMAGE_REUSED", first.upload_id),
        (FAR, "IMAGE_REUSED", reused.upload_id),
    ]
    assert found[1].details == {"other_pu_id": FIRST, "distance": 0}


async def test_same_unit_resubmission_is_not_image_reused(
    org: Organization, election: Election
) -> None:
    other_org = await make_org(OrgType.OBSERVER)
    await seed_copy(org, election, FIRST, phash=PHASH)
    again = await seed_copy(other_org, election, FIRST, phash=PHASH)  # same unit
    assert await check(again) == []
    assert await flags() == []


# --- idempotency, ledger, other rules ------------------------------------------------------------


async def test_run_checks_idempotent(org: Organization, election: Election) -> None:
    copy = await seed_copy(
        org,
        election,
        FAR,
        figures={"accredited": 488, "rejected": 3, "total_cast": 295},
        is_post_freeze=True,
    )
    first_run = await check(copy)
    assert sorted(f.check_code for f in first_run) == ["POST_FREEZE_ASSIGNMENT", "SUM_IDENTITY"]
    entries = await flag_entries()
    assert len(entries) == 2

    assert await check(copy) == []
    assert len(await flags()) == 2
    assert len(await flag_entries()) == 2


async def test_flag_ledger_payload_has_no_figures(org: Organization, election: Election) -> None:
    copy = await seed_copy(org, election, FAR, figures={"accredited": 488})
    [flag] = await check(copy)
    [entry] = await flag_entries()
    assert entry.actor == "system"
    assert entry.payload == {
        "flag_id": str(flag.id),
        "upload_id": str(copy.upload_id),
        "pu_id": FAR,
        "check_code": "SUM_IDENTITY",
        "severity": "HIGH",
        "rule_version": "1.0.0",
    }


async def test_sum_identity_flag_explains_with_figures(
    org: Organization, election: Election
) -> None:
    copy = await seed_copy(org, election, FAR, figures={"accredited": 488, "rejected": 3})
    [flag] = await check(copy)
    assert flag.check_code == "SUM_IDENTITY"
    assert flag.details == {"votes_sum": 292, "rejected": 3, "accredited": 488, "difference": 193}
    assert flag.explanation == (
        "Party votes (292) plus rejected votes (3) give 295, but accredited voters are 488. "
        "The difference is 193."
    )
    assert flag.status == "OPEN"


async def test_overvote_uses_the_register_on_file(org: Organization, election: Election) -> None:
    # SIM-00500's registered voters come from polling_units; push accredited above them.
    async with get_sessionmaker()() as session:
        unit = await session.get(PollingUnit, FAR)
    assert unit is not None
    over = unit.registered_voters + 1
    votes = (1, 2, 3, 4, 5)
    figures = {"accredited": over, "rejected": over - 15, "total_valid": 15, "total_cast": over}
    copy = await seed_copy(org, election, FAR, votes=votes, figures=figures)
    found = await check(copy)
    assert [f.check_code for f in found] == ["OVERVOTE"]
    assert found[0].details == {"accredited": over, "registered": unit.registered_voters}


async def test_upload_not_extracted_is_skipped(org: Organization, election: Election) -> None:
    copy = await seed_copy(
        org, election, FAR, figures={"accredited": 488}, status=UploadStatus.PROCESSING
    )
    assert await check(copy) == []
    assert await flags() == []


# --- the job and the next job --------------------------------------------------------------------


async def test_run_checks_job_runs_and_enqueues_compare_when_revealed(
    org: Organization, election: Election
) -> None:
    copy = await seed_copy(org, election, FAR, figures={"accredited": 488})
    now = utcnow()
    async with get_sessionmaker()() as session, session.begin():
        session.add(UnitClosure(election_id=election.id, pu_id=FAR, closed_at=now, revealed_at=now))
        await enqueue(session, JobKind.RUN_CHECKS, {"upload_id": str(copy.upload_id)})
    assert await Runner(get_sessionmaker(), concurrency=1, poll_seconds=0.05).run_once()

    assert [f.check_code for f in await flags()] == ["SUM_IDENTITY"]
    [compare] = await jobs(JobKind.COMPARE_UNIT)
    assert compare.payload == {"pu_id": FAR}
    # A second run is deduplicated against the pending COMPARE_UNIT job.
    await check(copy)
    assert len(await jobs(JobKind.COMPARE_UNIT)) == 1


async def test_unrevealed_unit_does_not_enqueue_compare(
    org: Organization, election: Election
) -> None:
    await check(await seed_copy(org, election, FAR, figures={"accredited": 488}))
    assert await jobs(JobKind.COMPARE_UNIT) == []


# --- API -----------------------------------------------------------------------------------------


async def test_upload_detail_returns_flags_in_contract_shape(client: AsyncClient) -> None:
    officer = await make_officer(client, await make_org(), await make_election(phase="POLLING"))
    body = await upload_ok(client, officer)
    upload_id = uuid.UUID(body["upload"]["id"])
    figures: dict[str, Any] = {
        "pu_code": 12,
        "votes_A": 63,
        "votes_B": 71,
        "votes_C": 69,
        "votes_D": 30,
        "votes_E": 59,
        "accredited": 488,
        "rejected": 3,
        "total_valid": 292,
        "total_cast": 295,
    }
    async with get_sessionmaker()() as session, session.begin():
        upload = await session.get(Upload, upload_id)
        assert upload is not None
        upload.status = UploadStatus.EXTRACTED
        session.add_all(
            UploadField(
                upload_id=upload_id,
                field=name,
                read1_value=value,
                read2_value=value,
                words_value=None,
                typed_value=None,
                final_value=value,
                confidence="HIGH",
                verified=True,
            )
            for name, value in figures.items()
        )
    await check(Copy(upload_id, "SIM-00012"))

    response = await client.get(f"/api/v1/uploads/{upload_id}", headers=officer.headers)
    assert response.status_code == 200, response.text
    [flag] = response.json()["flags"]
    assert set(flag) == FLAG_KEYS
    assert flag["pu_id"] == "SIM-00012"
    assert flag["upload_id"] == str(upload_id)
    assert flag["check_code"] == "SUM_IDENTITY"
    assert flag["rule_version"] == "1.0.0"
    assert flag["severity"] == "HIGH"
    assert flag["status"] == "OPEN"
    expected = {"votes_sum": 292, "rejected": 3, "accredited": 488, "difference": 193}
    assert flag["details"] == expected
    assert flag["explanation"].startswith("Party votes (292) plus rejected votes (3) give 295")
    assert flag["benign_causes"][0] == "An arithmetic slip when the form was filled in"
    assert flag["created_at"].endswith("Z")
