"""Ledger append against Postgres, and the pure verifier on records read back."""

import asyncio
import dataclasses

import pytest
from sqlalchemy import select

from app.core.time import from_iso, to_iso
from app.db.models import LedgerEntry
from app.ledger import EventType, append, keys
from app.ledger.constants import ZERO_HASH
from app.ledger.verify import EntryRecord, VerifyResult, payload_hash, verify_chain
from app.repositories import ledger as ledger_repo
from tests.db import get_sessionmaker

ALL = (0, 2**62)


def public_keys() -> dict[str, str]:
    return {keys.key_id(): keys.public_key_b64url()}


async def append_committed(actor: str = "system", **payload: object) -> LedgerEntry:
    async with get_sessionmaker()() as session, session.begin():
        return await append(session, EventType.LOGIN, actor, dict(payload))


async def read_records() -> list[EntryRecord]:
    async with get_sessionmaker()() as session:
        rows = await ledger_repo.get_range(session, *ALL)
        return [ledger_repo.to_record(row) for row in rows]


def verify(records: list[EntryRecord]) -> VerifyResult:
    return verify_chain(records, public_keys())


async def test_three_appends_form_a_valid_chain() -> None:
    await append_committed("OFF-3a9c1f", user="OFF-3a9c1f")
    await append_committed("ADM-77b2e0", user="ADM-77b2e0", nested={"b": [1, None, True]})
    await append_committed("system", note="Àdùnní ✓")
    records = await read_records()

    assert len(records) == 3
    assert records[0].prev_hash == ZERO_HASH
    assert records[1].prev_hash == records[0].entry_hash
    assert records[2].prev_hash == records[1].entry_hash
    assert verify(records) == VerifyResult(True, 3, None, None)


async def test_latest_returns_last_entry() -> None:
    async with get_sessionmaker()() as session:
        assert await ledger_repo.latest(session) is None
    await append_committed(user="OFF-3a9c1f")
    last = await append_committed(user="OFF-3a9c1f")
    async with get_sessionmaker()() as session:
        found = await ledger_repo.latest(session)
        assert found is not None
        assert found.seq == last.seq


@pytest.mark.committing
async def test_concurrent_appends_do_not_fork() -> None:
    await asyncio.gather(*(append_committed(i=i) for i in range(20)))
    records = await read_records()
    assert len(records) == 20
    assert verify(records).ok
    assert len({r.prev_hash for r in records}) == 20  # no two entries share a parent


async def test_append_requires_transaction() -> None:
    async with get_sessionmaker()() as session:
        with pytest.raises(RuntimeError, match="transaction"):
            await append(session, EventType.LOGIN, "system", {})


async def test_payload_with_secret_key_rejected() -> None:
    async with get_sessionmaker()() as session, session.begin():
        with pytest.raises(ValueError, match="secret key"):
            await append(session, EventType.LOGIN, "system", {"a": {"pin": "1"}})


async def test_payload_with_float_rejected() -> None:
    async with get_sessionmaker()() as session, session.begin():
        with pytest.raises(ValueError, match="float"):
            await append(session, EventType.FLAG, "system", {"ratio": 0.5})


async def test_bad_actor_rejected() -> None:
    async with get_sessionmaker()() as session, session.begin():
        with pytest.raises(ValueError, match="actor"):
            await append(session, EventType.LOGIN, "Amina Bello", {})


async def test_rejected_payload_writes_nothing() -> None:
    async with get_sessionmaker()() as session, session.begin():
        with pytest.raises(ValueError):
            await append(session, EventType.LOGIN, "system", {"token": "x"})
    assert await read_records() == []


# ---- tampering, on records read from the database --------------------------------


@pytest.fixture
async def chain() -> list[EntryRecord]:
    for i in range(4):
        await append_committed("OFF-3a9c1f", step=i, unit="SIM-00012")
    records = await read_records()
    assert verify(records).ok
    return records


async def test_changed_payload_is_payload_hash(chain: list[EntryRecord]) -> None:
    chain[2] = dataclasses.replace(chain[2], payload={"step": 99, "unit": "SIM-00012"})
    assert verify(chain) == VerifyResult(False, 2, chain[2].seq, "PAYLOAD_HASH")


async def test_changed_payload_and_its_hash_is_entry_hash(chain: list[EntryRecord]) -> None:
    payload = {"step": 99, "unit": "SIM-00012"}
    chain[2] = dataclasses.replace(chain[2], payload=payload, payload_sha256=payload_hash(payload))
    result = verify(chain)
    assert result.reason == "ENTRY_HASH"
    assert result.first_bad_seq == chain[2].seq


async def test_swapped_order_is_detected(chain: list[EntryRecord]) -> None:
    chain[1], chain[2] = chain[2], chain[1]
    result = verify(chain)
    assert not result.ok
    assert result.reason in {"SEQ_ORDER", "PREV_LINK"}


async def test_dropped_entry_is_prev_link(chain: list[EntryRecord]) -> None:
    del chain[1]
    assert verify(chain).reason == "PREV_LINK"


async def test_wrong_signature_is_signature(chain: list[EntryRecord]) -> None:
    chain[3] = dataclasses.replace(chain[3], server_sig=chain[2].server_sig)
    assert verify(chain) == VerifyResult(False, 3, chain[3].seq, "SIGNATURE")


async def test_unknown_key_id_is_unknown_key(chain: list[EntryRecord]) -> None:
    chain[0] = dataclasses.replace(chain[0], key_id="srv-other")
    assert verify(chain) == VerifyResult(False, 0, chain[0].seq, "UNKNOWN_KEY")


async def test_partial_range_verifies_with_expected_first_prev(chain: list[EntryRecord]) -> None:
    tail = chain[2:]
    assert verify_chain(tail, public_keys(), expected_first_prev=chain[1].entry_hash).ok
    assert verify_chain(tail, public_keys()).reason == "PREV_LINK"


async def test_created_at_round_trips() -> None:
    appended = await append_committed(user="OFF-3a9c1f")
    used_in_hash = to_iso(appended.created_at)
    async with get_sessionmaker()() as session:
        stored = (
            await session.execute(select(LedgerEntry).where(LedgerEntry.seq == appended.seq))
        ).scalar_one()
    assert to_iso(stored.created_at) == used_in_hash
    assert from_iso(used_in_hash) == stored.created_at


async def test_gaps_in_seq_still_verify() -> None:
    class Abort(Exception):
        pass

    first = await append_committed(n=1)
    rolled_back_seq = 0
    with pytest.raises(Abort):
        async with get_sessionmaker()() as session, session.begin():
            rolled_back = await append(session, EventType.LOGIN, "system", {"n": 2})
            rolled_back_seq = rolled_back.seq
            raise Abort  # the transaction rolls back; the sequence value stays consumed
    third = await append_committed(n=3)

    records = await read_records()
    assert [r.seq for r in records] == [first.seq, third.seq]
    assert third.seq > rolled_back_seq > first.seq
    assert records[1].prev_hash == records[0].entry_hash
    assert verify(records).ok
