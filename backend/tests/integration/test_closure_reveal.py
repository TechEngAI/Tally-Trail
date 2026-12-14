"""BE-14: closing a unit, closure confirmations and disputes, manual and automatic reveal."""

import asyncio
import uuid
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from app.core.time import utcnow
from app.db.enums import JobStatus, OrgType, UploadStatus
from app.db.models import Election, Flag, Job, LedgerEntry, UnitClosure, UnitSummary, Upload
from app.services import reveal
from app.services.checks import run_checks
from app.worker import registry
from app.worker.handlers import reveal_due as reveal_due_handler
from app.worker.kinds import JobKind
from app.worker.queue import enqueue
from app.worker.runner import Runner
from tests.db import get_sessionmaker
from tests.factories import make_election, make_org
from tests.integration.test_checks import seed_copy
from tests.integration.test_uploads import Officer, make_officer, upload_ok

PU = "SIM-00012"
OTHER_PU = "SIM-00013"
NOTE = "Officer closed before our agent's copy was signed."


def close_url(pu_id: str = PU) -> str:
    return f"/api/v1/units/{pu_id}/close"


def confirm_url(pu_id: str = PU) -> str:
    return f"/api/v1/units/{pu_id}/closure-confirmations"


@pytest.fixture(autouse=True)
def reveal_due_registered() -> Iterator[None]:
    if registry.get(JobKind.REVEAL_DUE) is None:
        registry.register(JobKind.REVEAL_DUE)(reveal_due_handler.reveal_due)
    yield


@pytest.fixture
async def election() -> Election:
    return await make_election(phase="POLLING")


@pytest.fixture
async def inec(client: AsyncClient, election: Election) -> Officer:
    return await make_officer(client, await make_org(OrgType.INEC), election)


@pytest.fixture
async def agent(client: AsyncClient, election: Election) -> Officer:
    return await make_officer(client, await make_org(OrgType.PARTY), election)


@pytest.fixture
async def observer(client: AsyncClient, election: Election) -> Officer:
    return await make_officer(client, await make_org(OrgType.OBSERVER), election)


def error(response: Any) -> dict[str, Any]:
    body: dict[str, Any] = response.json()["error"]
    return body


async def ledger(*event_types: str) -> list[LedgerEntry]:
    async with get_sessionmaker()() as session:
        rows = await session.scalars(
            select(LedgerEntry)
            .where(LedgerEntry.event_type.in_(event_types))
            .order_by(LedgerEntry.seq)
        )
        return list(rows)


async def jobs(kind: JobKind, status: JobStatus | None = None) -> list[Job]:
    async with get_sessionmaker()() as session:
        stmt = select(Job).where(Job.kind == kind.value)
        if status is not None:
            stmt = stmt.where(Job.status == status)
        return list(await session.scalars(stmt.order_by(Job.id)))


async def unit_flags(code: str) -> list[Flag]:
    async with get_sessionmaker()() as session:
        rows = await session.scalars(
            select(Flag).where(Flag.check_code == code).order_by(Flag.pu_id, Flag.created_at)
        )
        return list(rows)


async def closures() -> dict[str, UnitClosure]:
    async with get_sessionmaker()() as session:
        return {c.pu_id: c for c in await session.scalars(select(UnitClosure))}


async def revealed(election: Election, pu_id: str = PU) -> bool:
    async with get_sessionmaker()() as session:
        return await reveal.is_revealed(session, election.id, pu_id)


# --- close ---------------------------------------------------------------------------------------


async def test_inec_officer_closes_unit_reveals_and_enqueues_compare(
    client: AsyncClient, inec: Officer, election: Election
) -> None:
    assert not await revealed(election)
    response = await client.post(close_url(), json={}, headers=inec.headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"pu_id", "closed_at", "closed_by", "revealed_at"}
    assert body["pu_id"] == PU
    assert body["closed_by"] == inec.user.pseudonym
    assert body["closed_at"] == body["revealed_at"]
    assert body["closed_at"].endswith("Z")
    assert await revealed(election)

    entries = await ledger("UNIT_CLOSED", "UNIT_REVEALED")
    assert [(e.event_type, e.actor, e.payload) for e in entries] == [
        ("UNIT_CLOSED", inec.user.pseudonym, {"pu_id": PU}),
        ("UNIT_REVEALED", inec.user.pseudonym, {"pu_id": PU, "auto": False}),
    ]
    [compare] = await jobs(JobKind.COMPARE_UNIT)
    assert compare.payload == {"pu_id": PU}
    closure = (await closures())[PU]
    assert closure.closed_by == inec.user.id
    assert closure.auto_revealed is False


async def test_party_agent_cannot_close(client: AsyncClient, agent: Officer) -> None:
    response = await client.post(close_url(), json={}, headers=agent.headers)
    assert response.status_code == 403
    assert error(response)["code"] == "FORBIDDEN"
    assert await closures() == {}


async def test_observer_cannot_close(client: AsyncClient, observer: Officer) -> None:
    response = await client.post(close_url(), json={}, headers=observer.headers)
    assert error(response)["code"] == "FORBIDDEN"


async def test_close_other_unit_not_assigned(client: AsyncClient, inec: Officer) -> None:
    response = await client.post(close_url(OTHER_PU), json={}, headers=inec.headers)
    assert response.status_code == 403
    assert error(response)["code"] == "NOT_ASSIGNED"
    assert await closures() == {}


async def test_close_before_polling_election_not_active(client: AsyncClient) -> None:
    election = await make_election(phase="FROZEN")
    officer = await make_officer(client, await make_org(OrgType.INEC), election)
    response = await client.post(close_url(), json={}, headers=officer.headers)
    assert response.status_code == 409
    assert error(response)["code"] == "ELECTION_NOT_ACTIVE"


async def test_close_after_polls_closed_is_allowed(client: AsyncClient) -> None:
    election = await make_election(phase="CLOSED")
    officer = await make_officer(client, await make_org(OrgType.INEC), election)
    response = await client.post(close_url(), json={}, headers=officer.headers)
    assert response.status_code == 200, response.text


async def test_close_twice_unit_already_closed(client: AsyncClient, inec: Officer) -> None:
    assert (await client.post(close_url(), json={}, headers=inec.headers)).status_code == 200
    again = await client.post(close_url(), json={}, headers=inec.headers)
    assert again.status_code == 409
    assert error(again)["code"] == "UNIT_ALREADY_CLOSED"
    assert len(await ledger("UNIT_CLOSED")) == 1


async def test_close_after_auto_reveal_unit_already_closed(
    client: AsyncClient, inec: Officer, election: Election
) -> None:
    async with get_sessionmaker()() as session, session.begin():
        await reveal.reveal(session, election.id, PU, auto=True, actor="system")
    response = await client.post(close_url(), json={}, headers=inec.headers)
    assert error(response)["code"] == "UNIT_ALREADY_CLOSED"


@pytest.mark.committing
async def test_concurrent_close_only_one_succeeds(client: AsyncClient) -> None:
    election = await make_election(phase="POLLING")
    officer = await make_officer(client, await make_org(OrgType.INEC), election)
    responses = await asyncio.gather(
        *(client.post(close_url(), json={}, headers=officer.headers) for _ in range(2))
    )
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert len(await ledger("UNIT_CLOSED")) == 1
    assert len(await ledger("UNIT_REVEALED")) == 1


# --- closure confirmations -----------------------------------------------------------------------


async def test_dispute_requires_note_and_creates_flag_without_note_text(
    client: AsyncClient, agent: Officer, election: Election
) -> None:
    for body in ({"verdict": "DISPUTE"}, {"verdict": "DISPUTE", "note": "  too  short "}):
        response = await client.post(confirm_url(), json=body, headers=agent.headers)
        assert response.status_code == 422, response.text
        assert error(response)["details"][0]["field"] == "note"

    response = await client.post(
        confirm_url(), json={"verdict": "DISPUTE", "note": NOTE}, headers=agent.headers
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == {"pu_id", "verdict", "created_at"}
    assert (body["pu_id"], body["verdict"]) == (PU, "DISPUTE")

    [flag] = await unit_flags("CLOSURE_DISPUTED")
    assert flag.upload_id is None
    assert flag.pu_id == PU
    assert flag.severity == "MEDIUM"
    assert flag.details == {"before_closure": True}
    assert flag.explanation == (
        "An agent or observer at this unit disputed that counting had finished when the unit "
        "was closed."
    )
    assert flag.benign_causes == [
        "The agent's copy was still being signed",
        "A misunderstanding about the closing time",
    ]
    for text in (flag.explanation, *flag.benign_causes, str(flag.details)):
        assert NOTE not in text

    [disputed] = await ledger("CLOSURE_DISPUTED")
    assert disputed.actor == agent.user.pseudonym
    assert disputed.payload == {"pu_id": PU, "verdict": "DISPUTE", "note": NOTE}
    [flag_entry] = await ledger("FLAG")
    assert flag_entry.payload == {
        "flag_id": str(flag.id),
        "upload_id": None,
        "pu_id": PU,
        "check_code": "CLOSURE_DISPUTED",
        "severity": "MEDIUM",
        "rule_version": "1.0.0",
    }


async def test_dispute_after_closure_records_before_closure_false(
    client: AsyncClient, inec: Officer, observer: Officer
) -> None:
    assert (await client.post(close_url(), json={}, headers=inec.headers)).status_code == 200
    response = await client.post(
        confirm_url(), json={"verdict": "DISPUTE", "note": NOTE}, headers=observer.headers
    )
    assert response.status_code == 201
    [flag] = await unit_flags("CLOSURE_DISPUTED")
    assert flag.details == {"before_closure": False}


async def test_confirm_needs_no_note(client: AsyncClient, observer: Officer) -> None:
    confirm = {"verdict": "CONFIRM"}
    response = await client.post(confirm_url(), json=confirm, headers=observer.headers)
    assert response.status_code == 201, response.text
    assert response.json()["verdict"] == "CONFIRM"
    [entry] = await ledger("CLOSURE_CONFIRMED")
    assert entry.payload == {"pu_id": PU, "verdict": "CONFIRM", "note": None}
    assert await unit_flags("CLOSURE_DISPUTED") == []


async def test_note_over_500_chars_is_rejected(client: AsyncClient, agent: Officer) -> None:
    response = await client.post(
        confirm_url(), json={"verdict": "DISPUTE", "note": "x" * 501}, headers=agent.headers
    )
    assert response.status_code == 422


async def test_respond_twice_already_responded(client: AsyncClient, agent: Officer) -> None:
    first = await client.post(confirm_url(), json={"verdict": "CONFIRM"}, headers=agent.headers)
    assert first.status_code == 201
    second = await client.post(
        confirm_url(), json={"verdict": "DISPUTE", "note": NOTE}, headers=agent.headers
    )
    assert second.status_code == 409
    assert error(second)["code"] == "ALREADY_RESPONDED"
    assert await unit_flags("CLOSURE_DISPUTED") == []


async def test_inec_officer_cannot_confirm(client: AsyncClient, inec: Officer) -> None:
    response = await client.post(confirm_url(), json={"verdict": "CONFIRM"}, headers=inec.headers)
    assert response.status_code == 403
    assert error(response)["code"] == "FORBIDDEN"


async def test_confirm_other_unit_not_assigned(client: AsyncClient, agent: Officer) -> None:
    response = await client.post(
        confirm_url(OTHER_PU), json={"verdict": "CONFIRM"}, headers=agent.headers
    )
    assert error(response)["code"] == "NOT_ASSIGNED"


# --- automatic reveal ----------------------------------------------------------------------------


async def overdue_election() -> Election:
    """Polls closed more than 24 hours ago (auto_reveal_after_hours defaults to 24)."""
    return await make_election(polls_open_at=utcnow() - timedelta(days=3))


async def run_auto_reveal() -> list[str]:
    async with get_sessionmaker()() as session, session.begin():
        return await reveal.auto_reveal_due(session)


async def test_auto_reveal_only_after_deadline() -> None:
    election = await make_election(phase="CLOSED")  # closed an hour ago: deadline 23 h away
    await seed_copy(await make_org(OrgType.PARTY), election, PU)
    assert await run_auto_reveal() == []
    assert await closures() == {}

    async with get_sessionmaker()() as session, session.begin():
        await session.execute(
            update(Election)
            .where(Election.id == election.id)
            .values(auto_reveal_after=timedelta(hours=1))
        )
    assert await run_auto_reveal() == [PU]


async def test_auto_reveal_flags_units_with_uploads_only(client: AsyncClient) -> None:
    election = await overdue_election()
    party = await make_org(OrgType.PARTY)
    await seed_copy(party, election, "SIM-00001")
    await seed_copy(party, election, "SIM-00500")
    await seed_copy(await make_org(OrgType.OBSERVER), election, "SIM-00500")
    closed = await seed_copy(party, election, "SIM-00700")
    async with get_sessionmaker()() as session, session.begin():
        await reveal.reveal(session, election.id, closed.pu_id, auto=False, actor="OFF-000000")

    assert await run_auto_reveal() == ["SIM-00001", "SIM-00500"]

    rows = await closures()
    assert set(rows) == {"SIM-00001", "SIM-00500", "SIM-00700"}  # no row for units without uploads
    for pu_id in ("SIM-00001", "SIM-00500"):
        assert rows[pu_id].auto_revealed is True
        assert rows[pu_id].revealed_at is not None
        assert rows[pu_id].closed_at is None
    flags = await unit_flags("NOT_CLOSED_BY_OFFICER")
    assert [(f.pu_id, f.upload_id, f.severity) for f in flags] == [
        ("SIM-00001", None, "MEDIUM"),
        ("SIM-00500", None, "MEDIUM"),
    ]
    assert flags[0].explanation == (
        "No presiding officer marked this unit closed, so it was revealed automatically at the "
        "deadline."
    )
    assert flags[0].benign_causes == [
        "The officer's phone had no network",
        "The officer forgot to press Close",
    ]
    auto = [e for e in await ledger("UNIT_REVEALED") if e.payload["auto"] is True]
    assert [(e.actor, e.payload["pu_id"]) for e in auto] == [
        ("system", "SIM-00001"),
        ("system", "SIM-00500"),
    ]
    assert len(await ledger("FLAG")) == 2
    compared = {j.payload["pu_id"] for j in await jobs(JobKind.COMPARE_UNIT)}
    assert compared == {"SIM-00001", "SIM-00500", "SIM-00700"}


async def test_auto_reveal_idempotent() -> None:
    election = await overdue_election()
    await seed_copy(await make_org(OrgType.PARTY), election, PU)
    assert await run_auto_reveal() == [PU]
    counts = (len(await ledger("UNIT_REVEALED", "FLAG")), len(await jobs(JobKind.COMPARE_UNIT)))
    assert await run_auto_reveal() == []
    assert len(await unit_flags("NOT_CLOSED_BY_OFFICER")) == 1
    assert (
        len(await ledger("UNIT_REVEALED", "FLAG")),
        len(await jobs(JobKind.COMPARE_UNIT)),
    ) == counts


async def test_auto_reveal_works_in_batches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reveal, "AUTO_REVEAL_BATCH", 1)
    election = await overdue_election()
    party = await make_org(OrgType.PARTY)
    await seed_copy(party, election, "SIM-00001")
    await seed_copy(party, election, "SIM-00002")
    assert await run_auto_reveal() == ["SIM-00001"]
    assert len(await jobs(JobKind.REVEAL_DUE, JobStatus.PENDING)) == 1  # the rest follows
    assert await run_auto_reveal() == ["SIM-00002"]


async def test_reveal_due_job_runs_through_the_worker() -> None:
    election = await overdue_election()
    await seed_copy(await make_org(OrgType.PARTY), election, PU)
    async with get_sessionmaker()() as session, session.begin():
        await enqueue(session, JobKind.REVEAL_DUE, {})
    assert await Runner(get_sessionmaker(), concurrency=1, poll_seconds=0.05).run_once()
    [done] = await jobs(JobKind.REVEAL_DUE)
    assert done.status == JobStatus.DONE
    assert await revealed(election)


async def test_no_current_election_reveals_nothing() -> None:
    assert await run_auto_reveal() == []


# --- late uploads --------------------------------------------------------------------------------


async def late_upload(client: AsyncClient, inec: Officer, agent: Officer) -> uuid.UUID:
    """Close the unit, then the agent uploads (late); its EXTRACT step is simulated."""
    assert (await client.post(close_url(), json={}, headers=inec.headers)).status_code == 200
    body = await upload_ok(client, agent)
    assert body["upload"]["is_late"] is True
    upload_id = uuid.UUID(body["upload"]["id"])
    async with get_sessionmaker()() as session, session.begin():
        await session.execute(
            update(Upload).where(Upload.id == upload_id).values(status=UploadStatus.EXTRACTED)
        )
        # Only the late upload's own checks are of interest: settle the earlier jobs.
        await session.execute(update(Job).values(status=JobStatus.DONE))
    async with get_sessionmaker()() as session, session.begin():
        await run_checks(session, {"upload_id": str(upload_id)})
    return upload_id


async def test_late_upload_after_reveal_enqueues_compare(
    client: AsyncClient, inec: Officer, agent: Officer
) -> None:
    await late_upload(client, inec, agent)
    [pending] = await jobs(JobKind.COMPARE_UNIT, JobStatus.PENDING)
    assert pending.payload == {"pu_id": PU}


@pytest.mark.xfail(strict=False, reason="COMPARE_UNIT has no handler until BE-15")
async def test_late_upload_is_compared(
    client: AsyncClient, inec: Officer, agent: Officer, election: Election
) -> None:
    await late_upload(client, inec, agent)
    assert await Runner(get_sessionmaker(), concurrency=1, poll_seconds=0.05).run_once()
    [compare] = await jobs(JobKind.COMPARE_UNIT)
    assert compare.status == JobStatus.DONE
    async with get_sessionmaker()() as session:
        summary = await session.get(UnitSummary, (election.id, PU))
    assert summary is not None
