"""Byte encodings shared by signatures, hashes and the ledger."""

import base64
import hashlib


def b64url_encode(data: bytes) -> str:
    """Encode bytes as base64url without padding."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(text: str) -> bytes:
    """Decode base64url text, with or without padding. Raises ValueError on invalid input."""
    padded = text + "=" * (-len(text) % 4)
    try:
        return base64.b64decode(padded.encode("ascii"), altchars=b"-_", validate=True)
    except (ValueError, UnicodeEncodeError) as exc:
        raise ValueError("invalid base64url") from exc


def sha256_hex(data: bytes) -> str:
    """Lowercase hex SHA-256 of the bytes (64 characters)."""
    return hashlib.sha256(data).hexdigest()
