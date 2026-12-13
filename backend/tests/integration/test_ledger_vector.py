"""Frozen ledger test vector (tests/vectors/ledger_v1.json).

Three entries appended with the test seed (tests/conftest.py) at fixed times, plus the Merkle
root and every proof over their entry hashes. append + merkle_root must reproduce the file byte
for byte; BE-18's offline verifier checks the same file.

Regenerate only on a deliberate format change:
    UPDATE_LEDGER_VECTOR=1 pytest tests/integration/test_ledger_vector.py
"""

import json
import os
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.ledger import EventType, append, keys
from app.ledger import service as ledger_service
from app.ledger.merkle import merkle_proof, merkle_root, verify_proof
from app.ledger.verify import EntryRecord, verify_chain
from app.repositories import ledger as ledger_repo
from tests.db import get_sessionmaker

# Needs ledger seq to start at 1, which only the truncate-based cleanup guarantees
# (sequences are not transactional, so rolled-back tests still advance them).
pytestmark = pytest.mark.committing

VECTOR_PATH = Path(__file__).resolve().parents[1] / "vectors" / "ledger_v1.json"

TIMES = [
    datetime(2026, 12, 14, 9, 15, 2, 123456, tzinfo=UTC),
    datetime(2026, 12, 14, 9, 16, 30, 0, tzinfo=UTC),
    datetime(2026, 12, 14, 13, 52, 10, 482113, tzinfo=UTC),
]

ENTRIES: list[tuple[EventType, str, dict[str, object]]] = [
    (EventType.LOGIN, "OFF-3a9c1f", {"user": "OFF-3a9c1f"}),
    (
        EventType.INVITE_PROPOSED,
        "ADM-77b2e0",
        {
            "invite_id": "7b6a5c4d-3e2f-4a1b-9c8d-7e6f5a4b3c99",
            "is_post_freeze": False,
            "pu_id": "SIM-00012",
            "role": "OFFICER",
        },
    ),
    (
        EventType.UPLOAD,
        "OFF-3a9c1f",
        {
            "upload_id": "3c2b1a09-8f7e-4d6c-9b5a-4f3e2d1c0b11",
            "pu_id": "SIM-00012",
            "image_sha256": "9f2c" + "0" * 58 + "e1",
            "typed": {"accredited": 300, "rejected": 8, "total_cast": 300, "total_valid": 292},
            "note": "Àdùnní ✓ unicode kept as-is",
            "late": None,
        },
    ),
]


@pytest.fixture
def frozen_clock(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    times = iter(TIMES)
    monkeypatch.setattr(ledger_service, "utcnow", lambda: next(times))
    yield


async def build_vector() -> dict[str, object]:
    for event_type, actor, payload in ENTRIES:
        async with get_sessionmaker()() as session, session.begin():
            await append(session, event_type, actor, payload)
    async with get_sessionmaker()() as session:
        rows = await ledger_repo.get_range(session, 0, 2**62)
    records = [ledger_repo.to_record(row) for row in rows]
    leaves = [bytes.fromhex(r.entry_hash) for r in records]
    return {
        "version": 1,
        "description": (
            "TallyTrail ledger test vector: three entries signed with the TEST seed (not a "
            "production key), and the RFC 6962-style Merkle root and proofs over their "
            "entry hashes."
        ),
        "key_id": keys.key_id(),
        "public_key": keys.public_key_b64url(),
        "entries": [
            {
                "seq": r.seq,
                "event_type": r.event_type,
                "actor": r.actor,
                "payload": dict(r.payload),
                "payload_sha256": r.payload_sha256,
                "prev_hash": r.prev_hash,
                "entry_hash": r.entry_hash,
                "key_id": r.key_id,
                "server_sig": r.server_sig,
                "created_at": r.created_at,
            }
            for r in records
        ],
        "merkle": {
            "leaves": [r.entry_hash for r in records],
            "root": merkle_root(leaves),
            "proofs": [merkle_proof(leaves, i) for i in range(len(leaves))],
        },
    }


def render(vector: dict[str, object]) -> str:
    return json.dumps(vector, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


async def test_append_and_merkle_reproduce_frozen_vector(frozen_clock: None) -> None:
    vector = await build_vector()
    rendered = render(vector)
    if os.environ.get("UPDATE_LEDGER_VECTOR") == "1":
        VECTOR_PATH.parent.mkdir(parents=True, exist_ok=True)
        VECTOR_PATH.write_text(rendered, encoding="utf-8", newline="\n")
        pytest.skip(f"wrote {VECTOR_PATH}")
    assert VECTOR_PATH.read_text(encoding="utf-8") == rendered


def test_frozen_vector_verifies_on_its_own() -> None:
    """Uses only the file: what an offline verifier sees."""
    vector = json.loads(VECTOR_PATH.read_text(encoding="utf-8"))
    records = [EntryRecord(**entry) for entry in vector["entries"]]
    result = verify_chain(records, {vector["key_id"]: vector["public_key"]})
    assert result.ok, result
    merkle = vector["merkle"]
    for leaf_hex, proof in zip(merkle["leaves"], merkle["proofs"], strict=True):
        assert verify_proof(bytes.fromhex(leaf_hex), proof, merkle["root"])
