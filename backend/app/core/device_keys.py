"""Device signing keys (contract §1.8), pure: standard library + `cryptography`, no app imports.

- Device key: ECDSA P-256 public key as a JWK {"kty": "EC", "crv": "P-256", "x", "y"}.
- Fingerprint: RFC 7638 JWK thumbprint (SHA-256), base64url without padding.
- Signature: ECDSA P-256 with SHA-256 over the canonical capture bytes, sent as 64-byte r||s,
  base64url without padding. (The phone hashes the canonical bytes with SHA-256 and signs that
  digest; verifying ECDSA(SHA256) over the message is the same operation.)
"""

import base64
import binascii
import hashlib
import json
import re
from collections.abc import Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

COORDINATE_BYTES = 32
SIGNATURE_BYTES = 64
# Required members per key type for the RFC 7638 thumbprint (RSA only for the RFC's example).
THUMBPRINT_MEMBERS: dict[str, tuple[str, ...]] = {
    "EC": ("crv", "kty", "x", "y"),
    "RSA": ("e", "kty", "n"),
}
_B64URL = re.compile(r"^[A-Za-z0-9_-]*$")


def _b64url_decode(text: str) -> bytes:
    """Strict base64url without padding. Raises ValueError."""
    if not isinstance(text, str) or not _B64URL.match(text) or len(text) % 4 == 1:
        raise ValueError("not base64url without padding")
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError) as exc:
        raise ValueError("not base64url without padding") from exc


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def parse_p256_jwk(jwk: Mapping[str, object]) -> ec.EllipticCurvePublicKey:
    """Load a P-256 public key from a JWK. Raises ValueError with the reason.

    Extra members are ignored, except `d`: a private key must never be sent.
    """
    if not isinstance(jwk, Mapping):
        raise ValueError("JWK must be an object")
    if "d" in jwk:
        raise ValueError("private key member 'd' must not be sent")
    if jwk.get("kty") != "EC":
        raise ValueError("kty must be EC")
    if jwk.get("crv") != "P-256":
        raise ValueError("crv must be P-256")
    coordinates = []
    for name in ("x", "y"):
        value = jwk.get(name)
        if not isinstance(value, str):
            raise ValueError(f"{name} is required")
        raw = _b64url_decode(value)
        if len(raw) != COORDINATE_BYTES:
            raise ValueError(f"{name} must decode to {COORDINATE_BYTES} bytes")
        coordinates.append(int.from_bytes(raw, "big"))
    try:
        return ec.EllipticCurvePublicNumbers(
            coordinates[0], coordinates[1], ec.SECP256R1()
        ).public_key()
    except ValueError as exc:
        raise ValueError("point is not on the P-256 curve") from exc


def jwk_thumbprint(jwk: Mapping[str, object]) -> str:
    """RFC 7638 thumbprint: SHA-256 of the canonical JSON of the required members, base64url.

    Raises ValueError for an unsupported key type or a missing/non-string member.
    """
    members = THUMBPRINT_MEMBERS.get(str(jwk.get("kty")))
    if members is None:
        raise ValueError("unsupported kty")
    required: dict[str, str] = {}
    for name in members:
        value = jwk.get(name)
        if not isinstance(value, str):
            raise ValueError(f"{name} is required")
        required[name] = value
    canonical = json.dumps(required, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return _b64url_encode(hashlib.sha256(canonical.encode("utf-8")).digest())


def verify_device_signature(
    jwk: Mapping[str, object], message: bytes, signature_b64url: str
) -> bool:
    """True if `signature_b64url` (64-byte r||s) is a valid ECDSA P-256/SHA-256 signature of
    `message` by the JWK's key. Never raises: bad keys, encodings or lengths give False."""
    try:
        key = parse_p256_jwk(jwk)
        raw = _b64url_decode(signature_b64url)
        if len(raw) != SIGNATURE_BYTES:
            return False
        r = int.from_bytes(raw[:32], "big")
        s = int.from_bytes(raw[32:], "big")
        key.verify(encode_dss_signature(r, s), message, ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError, TypeError):
        return False
    return True
