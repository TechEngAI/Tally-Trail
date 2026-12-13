"""The server's Ed25519 signing key, loaded once from SERVER_SIGNING_KEY."""

from functools import lru_cache

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.core.config import get_settings
from app.core.encoding import b64url_decode, b64url_encode
from app.ledger.verify import verify_ed25519

__all__ = ["generate_seed", "key_id", "public_key_b64url", "sign", "verify_ed25519"]


@lru_cache
def _private_key() -> Ed25519PrivateKey:
    secret = get_settings().server_signing_key
    if secret is None:
        raise RuntimeError("SERVER_SIGNING_KEY is not configured")
    return Ed25519PrivateKey.from_private_bytes(b64url_decode(secret.get_secret_value()))


def sign(data: bytes) -> str:
    """Ed25519 signature of `data`, base64url without padding."""
    return b64url_encode(_private_key().sign(data))


def public_key_b64url() -> str:
    """Raw 32-byte public key, base64url without padding."""
    return b64url_encode(_private_key().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))


def key_id() -> str:
    """Identifier published with the server key (SERVER_KEY_ID)."""
    return get_settings().server_key_id


def generate_seed() -> tuple[str, str]:
    """A new random seed and its public key, both base64url (for `python -m app.cli`)."""
    private = Ed25519PrivateKey.generate()
    seed = private.private_bytes_raw()
    public = private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return b64url_encode(seed), b64url_encode(public)
