"""BE-15: the COMPARE_UNIT job on real rows (end to end, late copies, waiting, idempotency)."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from app.db.enums import JobStatus, OrgType, SourceRole, UploadStatus
from app.db.models import Election, Flag, Job, LedgerEntry, Organization, UnitSummary, User
from app.ocr.client import FakeOcrClient, image_digest
from app.ocr.words import to_words_upper
from app.services import reveal
from app.services.checks import run_checks
from app.services.comparison import PendingExtractionError, compare_after_last_retry, compare_unit
from app.services.extraction import use_ocr_clients
from app.worker import registry
from app.worker.handlers import compare_unit as compare_handler
from app.worker.kinds import JobKind
from app.worker.queue import MAX_ATTEMPTS
from app.worker.runner import Runner
from tests.capture import clean_jpeg
from tests.db import get_sessionmaker
from tests.factories import make_election, make_org
from tests.integration.test_checks import Copy, seed_copy
from tests.integration.test_extraction import registered_on_file
from tests.integration.test_uploads import make_officer, upload_ok

PU = "SIM-00012"
LONG_AGO = datetime(2000, 1, 1, tzinfo=UTC)
PARTY_VOTES = (63, 71, 69, 30, 59)  # sums to 292 with the default totals of seed_copy
INEC_VOTES = (163, 71, 69, 30, 59)  # votes_A differs: 392


@pytest.fixture(autouse=True)
def compare_registered() -> Iterator[None]:
    if registry.get(JobKind.COMPARE_UNIT) is None:
        registry.register(JobKind.COMPARE_UNIT, on_final_failure=compare_handler.on_final_failure)(
            compare_handler.compare_unit
        )
    yield


@pytest.fixture
async def election() -> Election:
    return await make_election(phase="POLLING")


def runner() -> Runner:
    return Runner(get_sessionmaker(), concurrency=1, poll_seconds=0.05)


async def drain(limit: int = 50) -> int:
    """Run ready jobs until none is left; return how many ran."""
    ran = 0
    while ran < limit and await runner().run_once():
        ran += 1
    return ran


async def open_reveal(election: Election, pu_id: str = PU) -> None:
    async with get_sessionmaker()() as session, session.begin():
        await reveal.reveal(session, election.id, pu_id, auto=False, actor="system")


async def compare_now(pu_id: str = PU) -> list[Flag]:
    async with get_sessionmaker()() as session, session.begin():
        return await compare_unit(session, {"pu_id": pu_id})


async def summary(election: Election, pu_id: str = PU) -> UnitSummary | None:
    async with get_sessionmaker()() as session:
        return await session.get(UnitSummary, (election.id, pu_id))


async def unit_flags(pu_id: str = PU) -> list[Flag]:
    async with get_sessionmaker()() as session:
        rows = await session.scalars(
            select(Flag)
            .where(Flag.pu_id == pu_id, Flag.upload_id.is_(None))
            .order_by(Flag.created_at, Flag.check_code)
        )
        return list(rows)


async def ledger(event_type: str) -> list[LedgerEntry]:
    async with get_sessionmaker()() as session:
        rows = await session.scalars(
            select(LedgerEntry)
            .where(LedgerEntry.event_type == event_type)
            .order_by(LedgerEntry.seq)
        )
        return list(rows)


async def jobs(kind: JobKind) -> list[Job]:
    async with get_sessionmaker()() as session:
        return list(await session.scalars(select(Job).where(Job.kind == kind.value)))


async def three_witnesses(election: Election, inec_votes: tuple[int, ...] = PARTY_VOTES) -> None:
    """INEC (accredited and totals matching its votes), one party and one observer copy."""
    inec_total = sum(inec_votes)
    await seed_copy(
        await make_org(OrgType.INEC),
        election,
        PU,
        votes=inec_votes,
        figures={
            "accredited": inec_total + 8,
            "total_valid": inec_total,
            "total_cast": inec_total + 8,
        },
    )
    await seed_copy(await make_org(OrgType.PARTY), election, PU, votes=PARTY_VOTES)
    await seed_copy(await make_org(OrgType.OBSERVER), election, PU, votes=PARTY_VOTES)


# --- end to end ----------------------------------------------------------------------------------


def sheet(votes: tuple[int, ...], rejected: int = 8) -> dict[str, int]:
    total = sum(votes)
    named = dict(zip(("votes_A", "votes_B", "votes_C", "votes_D", "votes_E"), votes, strict=True))
    return {
        "accredited": total + rejected,
        **named,
        "rejected": rejected,
        "total_valid": total,
        "total_cast": total + rejected,
    }


async def test_compare_job_end_to_end(client: AsyncClient, election: Election) -> None:
    officers = {
        "INEC": await make_officer(client, await make_org(OrgType.INEC), election),
        "PARTY": await make_officer(client, await make_org(OrgType.PARTY), election),
        "OBSERVER": await make_officer(client, await make_org(OrgType.OBSERVER), election),
    }
    registered = await registered_on_file()
    truth: dict[str, dict[str, Any]] = {}
    for seed, (role, officer) in enumerate(officers.items(), start=1):
        figures = sheet(INEC_VOTES if role == "INEC" else PARTY_VOTES)
        image = clean_jpeg(seed)
        counts = {"registered": registered, **figures}
        words = {name: to_words_upper(v) for name, v in counts.items()}
        truth[image_digest(image)] = {"fields": {"pu_code": PU, **counts}, "words": words}
        typed = {
            "pu_code": PU,
            "accredited": figures["accredited"],
            "total_valid": figures["total_valid"],
            "rejected": figures["rejected"],
            "total_cast": figures["total_cast"],
        }
        await upload_ok(client, officer, image, typed=typed)

    with use_ocr_clients(FakeOcrClient(truth), FakeOcrClient(truth, model="fake-2")):
        assert await drain() == 6  # EXTRACT and RUN_CHECKS for each copy
    close_url = f"/api/v1/units/{PU}/close"
    close = await client.post(close_url, json={}, headers=officers["INEC"].headers)
    assert close.status_code == 200, close.text
    assert await drain() == 1  # COMPARE_UNIT

    row = await summary(election)
    assert row is not None
    assert (row.status, row.witness_count, row.agreeing_roles) == (
        "DISCREPANCY",
        2,
        ["PARTY", "OBSERVER"],
    )
    [mismatch] = await unit_flags()
    assert mismatch.check_code == "COPY_MISMATCH"
    assert [d["field"] for d in mismatch.details["differences"]] == [
        "accredited",
        "votes_A",
        "total_valid",
        "total_cast",
    ]
    assert row.flag_count == 1
    [flag_entry] = await ledger("FLAG")
    assert flag_entry.payload["flag_id"] == str(mismatch.id)
    assert flag_entry.payload["upload_id"] is None
    assert [e.event_type for e in await ledger("UNIT_CLOSED")] == ["UNIT_CLOSED"]
    [done] = await jobs(JobKind.COMPARE_UNIT)
    assert done.status == JobStatus.DONE


async def test_consistent_unit_with_observer(election: Election) -> None:
    await three_witnesses(election)
    await open_reveal(election)
    assert await compare_now() == []
    row = await summary(election)
    assert row is not None
    assert (row.status, row.witness_count, row.agreeing_roles, row.flag_count) == (
        "CONSISTENT_OBSERVED",
        3,
        ["INEC", "PARTY", "OBSERVER"],
        0,
    )


async def test_single_source_unit(election: Election) -> None:
    await seed_copy(await make_org(OrgType.INEC), election, PU)
    await open_reveal(election)
    [flag] = await compare_now()
    assert (flag.check_code, flag.severity) == ("SINGLE_SOURCE", "INFO")
    assert flag.details == {"role": "INEC"}
    row = await summary(election)
    assert row is not None
    assert (row.status, row.witness_count) == ("SINGLE_SOURCE", 1)


async def test_irev_mismatch(election: Election) -> None:
    await seed_copy(await make_org(OrgType.INEC), election, PU)
    await seed_copy(await make_org(OrgType.PARTY), election, PU)
    irev_org = await make_org(OrgType.INEC)
    await seed_copy(irev_org, election, PU, votes=(63, 71, 69, 80, 9), source=SourceRole.IREV_MOCK)
    await open_reveal(election)
    [flag] = await compare_now()
    assert flag.check_code == "IREV_MISMATCH"
    assert flag.details == {
        "fields": [
            {"field": "votes_D", "inec": 30, "irev": 80},
            {"field": "votes_E", "inec": 59, "irev": 9},
        ]
    }
    row = await summary(election)
    assert row is not None
    assert (row.status, row.witness_count, row.agreeing_roles) == (
        "DISCREPANCY",
        2,
        ["INEC", "PARTY"],
    )


async def test_per_copy_high_flag_makes_discrepancy(election: Election) -> None:
    await seed_copy(await make_org(OrgType.INEC), election, PU, figures={"accredited": 488})
    party_org = await make_org(OrgType.PARTY)
    party = await seed_copy(party_org, election, PU, figures={"accredited": 488})
    async with get_sessionmaker()() as session, session.begin():
        copy_flags = await run_checks(session, {"upload_id": str(party.upload_id)})
    assert [f.severity for f in copy_flags] == ["HIGH"]
    await open_reveal(election)
    assert await compare_now() == []  # the copies agree with each other
    row = await summary(election)
    assert row is not None
    assert (row.status, row.flag_count, row.witness_count) == ("DISCREPANCY", 1, 2)


async def test_unrevealed_unit_is_not_compared(election: Election) -> None:
    await three_witnesses(election, inec_votes=INEC_VOTES)
    assert await compare_now() == []
    assert await summary(election) is None
    assert await unit_flags() == []


# --- late copies, waiting, idempotency -----------------------------------------------------------


async def test_late_copy_triggers_new_comparison(election: Election) -> None:
    await seed_copy(await make_org(OrgType.INEC), election, PU)
    await seed_copy(await make_org(OrgType.PARTY), election, PU)
    await open_reveal(election)
    assert await drain() == 1
    first = await summary(election)
    assert first is not None and first.status == "CONSISTENT_NOT_OBSERVED"

    late = await seed_copy(
        await make_org(OrgType.OBSERVER), election, PU, votes=(63, 71, 69, 31, 58), is_late=True
    )
    async with get_sessionmaker()() as session, session.begin():
        await run_checks(session, {"upload_id": str(late.upload_id)})  # enqueues COMPARE_UNIT
    assert await drain() == 1

    row = await summary(election)
    assert row is not None
    assert (row.status, row.witness_count, row.agreeing_roles) == (
        "DISCREPANCY",
        2,
        ["INEC", "PARTY"],
    )
    [mismatch] = await unit_flags()
    labels = [v["label"] for v in mismatch.details["differences"][0]["values"]]
    assert labels == ["INEC", "Party 1", "Observer 1"]


async def test_compare_waits_for_pending_extraction(election: Election) -> None:
    await seed_copy(await make_org(OrgType.INEC), election, PU)
    await seed_copy(await make_org(OrgType.PARTY), election, PU, status=UploadStatus.QUEUED)
    await open_reveal(election)
    with pytest.raises(PendingExtractionError):
        await compare_now()

    # Through the queue: retried, then compared with what exists after the last attempt.
    for attempt in range(1, MAX_ATTEMPTS + 1):
        async with get_sessionmaker()() as session, session.begin():
            await session.execute(update(Job).values(run_after=LONG_AGO))
        assert await runner().run_once()
        [job] = await jobs(JobKind.COMPARE_UNIT)
        assert job.attempts == attempt
        if attempt < MAX_ATTEMPTS:
            assert job.status == JobStatus.PENDING
            assert await summary(election) is None
    assert job.status == JobStatus.FAILED
    row = await summary(election)
    assert row is not None
    assert row.status == "SINGLE_SOURCE"  # only the INEC copy was extracted


async def test_failure_hook_ignores_other_errors(election: Election) -> None:
    await seed_copy(await make_org(OrgType.INEC), election, PU)
    await open_reveal(election)
    async with get_sessionmaker()() as session, session.begin():
        await compare_after_last_retry(session, {"pu_id": PU}, "RuntimeError")
    assert await summary(election) is None


async def test_compare_idempotent(election: Election) -> None:
    await three_witnesses(election, inec_votes=INEC_VOTES)
    await open_reveal(election)
    assert [f.check_code for f in await compare_now()] == ["COPY_MISMATCH"]
    before = (len(await unit_flags()), len(await ledger("FLAG")))
    first = await summary(election)
    assert first is not None
    first_state = (first.status, first.witness_count, first.agreeing_roles, first.flag_count)

    assert await compare_now() == []
    assert (len(await unit_flags()), len(await ledger("FLAG"))) == before
    again = await summary(election)
    assert again is not None
    assert (again.status, again.witness_count, again.agreeing_roles, again.flag_count) == (
        first_state
    )


async def test_unit_flag_details_contain_no_org_names_or_pseudonyms(election: Election) -> None:
    orgs: list[Organization] = [
        await make_org(OrgType.INEC, name="Commission Org Zeta"),
        await make_org(OrgType.PARTY, party_label="C", name="Party Org Kappa"),
        await make_org(OrgType.PARTY, party_label="D", name="Party Org Lambda"),
        await make_org(OrgType.OBSERVER, name="Observer Org Sigma"),
    ]
    copies: list[Copy] = [
        await seed_copy(orgs[0], election, PU, votes=INEC_VOTES),
        await seed_copy(orgs[1], election, PU),
        await seed_copy(orgs[2], election, PU),
        await seed_copy(orgs[3], election, PU),
        await seed_copy(
            await make_org(OrgType.INEC, name="Mock Feed Org Omega"),
            election,
            PU,
            votes=(1, 2, 3, 4, 282),
            source=SourceRole.IREV_MOCK,
        ),
    ]
    assert len(copies) == 5
    await open_reveal(election)
    found = await compare_now()
    assert sorted(f.check_code for f in found) == ["COPY_MISMATCH", "IREV_MISMATCH"]

    async with get_sessionmaker()() as session:
        users = list(await session.scalars(select(User)))
    forbidden = [o.name for o in orgs] + ["Mock Feed Org Omega"]
    forbidden += [u.pseudonym for u in users] + [u.display_name for u in users]
    for flag in await unit_flags():
        text = " ".join([json.dumps(flag.details), flag.explanation, *flag.benign_causes])
        for value in forbidden:
            assert value not in text
        assert "OFF-" not in text and "ADM-" not in text
        assert "Party C" not in text and "Party D" not in text
