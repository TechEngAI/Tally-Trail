"""Append entries to the evidence ledger inside the caller's transaction."""

import re

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.canonical import canonical_json
from app.core.encoding import sha256_hex
from app.core.time import to_iso, utcnow
from app.db.models import LedgerEntry
from app.ledger import keys
from app.ledger.constants import ZERO_HASH
from app.ledger.events import EventType
from app.ledger.verify import entry_hash
from app.repositories import ledger as ledger_repo

ACTOR_PATTERN = re.compile(r"^(OFF|ADM)-[0-9a-f]{6}$")
SYSTEM_ACTOR = "system"
FORBIDDEN_KEYS = frozenset(
    {
        "password",
        "pin",
        "secret",
        "code",
        "one_time_code",
        "token",
        "access_token",
        "refresh_token",
        "private_key",
        "seed",
    }
)


def _find_forbidden_key(value: object, path: str) -> str | None:
    if isinstance(value, dict):
        for key, item in value.items():
            child = f"{path}.{key}"
            if isinstance(key, str) and key.lower() in FORBIDDEN_KEYS:
                return child
            found = _find_forbidden_key(item, child)
            if found:
                return found
    elif isinstance(value, list):
        for index, item in enumerate(value):
            found = _find_forbidden_key(item, f"{path}[{index}]")
            if found:
                return found
    return None


def check_payload(payload: object) -> bytes:
    """Validate a payload and return its canonical bytes.

    Raises ValueError if it is not a dict, contains a float or a non-JSON type, or has a
    secret-looking key (password, pin, token, ...) at any depth.
    """
    if not isinstance(payload, dict):
        raise ValueError("ledger payload must be a dict")
    forbidden = _find_forbidden_key(payload, "$")
    if forbidden:
        raise ValueError(f"ledger payload must not contain secret key {forbidden}")
    try:
        return canonical_json(payload)
    except TypeError as exc:
        raise ValueError(f"ledger payload is not canonical JSON: {exc}") from exc


def check_actor(actor: str) -> None:
    """Raise ValueError unless `actor` is a pseudonym (OFF-/ADM-xxxxxx) or "system"."""
    if actor != SYSTEM_ACTOR and not ACTOR_PATTERN.match(actor):
        raise ValueError(f"invalid ledger actor {actor!r}")


async def append(
    session: AsyncSession, event_type: EventType, actor: str, payload: dict[str, object]
) -> LedgerEntry:
    """Append one signed entry within the caller's open transaction (no commit here).

    Raises RuntimeError outside a transaction and ValueError for a bad actor or payload.
    """
    if not session.in_transaction():
        raise RuntimeError("ledger.append must be called inside an open transaction")
    check_actor(actor)
    payload_sha256 = sha256_hex(check_payload(payload))
    event = EventType(event_type)

    await ledger_repo.acquire_append_lock(session)
    previous = await ledger_repo.latest(session)
    prev_hash = previous.entry_hash if previous is not None else ZERO_HASH
    seq = await ledger_repo.next_seq(session)
    created_at = utcnow()
    digest = entry_hash(seq, event.value, actor, to_iso(created_at), payload_sha256, prev_hash)

    entry = LedgerEntry(
        seq=seq,
        event_type=event.value,
        actor=actor,
        payload=payload,
        payload_sha256=payload_sha256,
        prev_hash=prev_hash,
        entry_hash=digest,
        key_id=keys.key_id(),
        server_sig=keys.sign(digest.encode("ascii")),
        created_at=created_at,
    )
    return await ledger_repo.insert(session, entry)
