"""Pure ledger chain verification.

Self-contained on purpose (standard library + `cryptography` only, no app settings or SQLAlchemy),
so the offline verifier (BE-18) can import or copy this file unchanged.
"""

import base64
import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

ZERO_HASH = "0" * 64

# Payloads are arbitrary JSON objects recorded by many features.
Payload = Mapping[str, Any]


@dataclass(frozen=True)
class EntryRecord:
    seq: int
    event_type: str
    actor: str
    payload: Payload
    payload_sha256: str
    prev_hash: str
    entry_hash: str
    key_id: str
    server_sig: str
    created_at: str  # ISO 8601, 6 decimals, Z


@dataclass(frozen=True)
class VerifyResult:
    ok: bool
    checked: int
    first_bad_seq: int | None
    reason: (
        str | None
    )  # SEQ_ORDER | PAYLOAD_HASH | ENTRY_HASH | PREV_LINK | UNKNOWN_KEY | SIGNATURE


def _canonical(value: object) -> bytes:
    # Contract §1.7. Inputs here were validated when appended (no floats).
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def payload_hash(payload: Payload) -> str:
    """sha256_hex(canonical_json(payload))."""
    return _sha256_hex(_canonical(dict(payload)))


def entry_hash(
    seq: int, event_type: str, actor: str, created_at: str, payload_sha256: str, prev_hash: str
) -> str:
    """sha256_hex(canonical_json(H)) with H as defined in tasks/BE-03.md."""
    header = {
        "actor": actor,
        "created_at": created_at,
        "event_type": event_type,
        "payload_sha256": payload_sha256,
        "prev_hash": prev_hash,
        "seq": seq,
    }
    return _sha256_hex(_canonical(header))


def verify_ed25519(public_key_b64url: str, data: bytes, signature_b64url: str) -> bool:
    """True if `signature_b64url` is a valid Ed25519 signature of `data`. Never raises."""
    try:
        key = Ed25519PublicKey.from_public_bytes(_b64url_decode(public_key_b64url))
        key.verify(_b64url_decode(signature_b64url), data)
    except (InvalidSignature, ValueError, TypeError):
        return False
    return True


def verify_chain(
    entries: Sequence[EntryRecord],
    public_keys: Mapping[str, str],
    expected_first_prev: str | None = None,
) -> VerifyResult:
    """Check every entry in order and stop at the first failure."""
    previous: EntryRecord | None = None
    for checked, entry in enumerate(entries):

        def fail(reason: str, entry: EntryRecord = entry, checked: int = checked) -> VerifyResult:
            return VerifyResult(False, checked, entry.seq, reason)

        if previous is not None and entry.seq <= previous.seq:
            return fail("SEQ_ORDER")
        if payload_hash(entry.payload) != entry.payload_sha256:
            return fail("PAYLOAD_HASH")
        recomputed = entry_hash(
            entry.seq,
            entry.event_type,
            entry.actor,
            entry.created_at,
            entry.payload_sha256,
            entry.prev_hash,
        )
        if recomputed != entry.entry_hash:
            return fail("ENTRY_HASH")
        if previous is not None:
            expected_prev = previous.entry_hash
        else:
            expected_prev = expected_first_prev if expected_first_prev is not None else ZERO_HASH
        if entry.prev_hash != expected_prev:
            return fail("PREV_LINK")
        public_key = public_keys.get(entry.key_id)
        if public_key is None:
            return fail("UNKNOWN_KEY")
        if not verify_ed25519(public_key, entry.entry_hash.encode("ascii"), entry.server_sig):
            return fail("SIGNATURE")
        previous = entry
    return VerifyResult(True, len(entries), None, None)
