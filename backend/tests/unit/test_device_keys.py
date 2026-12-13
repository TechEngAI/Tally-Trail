"""Device-key crypto (contract §1.8) and the frozen vector tests/vectors/device_sig_v1.json.

Regenerate the vector only on a deliberate format change:
    UPDATE_DEVICE_VECTOR=1 pytest tests/unit/test_device_keys.py
The mobile task reuses the file to prove the app's signatures verify here.
"""

import base64
import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from app.core.canonical import canonical_json
from app.core.device_keys import jwk_thumbprint, parse_p256_jwk, verify_device_signature

VECTOR_PATH = Path(__file__).resolve().parents[1] / "vectors" / "device_sig_v1.json"
P256_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551

# RFC 7515 appendix A.3 public key (also the contract §7 example): a valid P-256 point.
EXAMPLE_JWK = {
    "kty": "EC",
    "crv": "P-256",
    "x": "f83OJ3D2xF1Bg8vub9tLe1gHMzV76e8Tus9uPHvRVEU",
    "y": "x_FEzRu9m36HLN_tue659LNpXW6pCyStikYjKIWI5a0",
}

# RFC 7638 section 3.1 example RSA key and its expected thumbprint.
RFC7638_RSA_JWK = {
    "kty": "RSA",
    "n": (
        "0vx7agoebGcQSuuPiLJXZptN9nndrQmbXEps2aiAFbWhM78LhWx4cbbfAAtVT86zwu1RK7aPFFxuhDR1L6tSoc_BJECP"
        "ebWKRXjBZCiFV4n3oknjhMstn64tZ_2W-5JsGY4Hc5n9yBXArwl93lqt7_RN5w6Cf0h4QyQ5v-65YGjQR0_FDW2Qvzq"
        "Y368QQMicAtaSqzs8KJZgnYb9c7d0zgdAZHzu6qMQvRL5hajrn1n91CbOpbISD08qNLyrdkt-bFTWhAI4vMQFh6WeZu0"
        "fM4lFd2NcRwr3XPksINHaQ-G_xBniIqbw0Ls1jF44-csFCur-kEgU8awapJzKnqDKgw"
    ),
    "e": "AQAB",
    "alg": "RS256",
    "kid": "2011-04-29",
}
RFC7638_THUMBPRINT = "NzbLsXh8uDCcd-6MNwXF4W_7noWXFZAfHkxZsRGC9Xs"


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def b64u_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def jwk_of(key: ec.EllipticCurvePrivateKey) -> dict[str, str]:
    numbers = key.public_key().public_numbers()
    return {
        "kty": "EC",
        "crv": "P-256",
        "x": b64u(numbers.x.to_bytes(32, "big")),
        "y": b64u(numbers.y.to_bytes(32, "big")),
    }


def flip_first_bit(text: str) -> str:
    raw = bytearray(b64u_decode(text))
    raw[0] ^= 0x01
    return b64u(bytes(raw))


# ---- JWK parsing ---------------------------------------------------------------------------


def test_valid_key_parses_and_extra_members_are_ignored() -> None:
    assert parse_p256_jwk(EXAMPLE_JWK).curve.name == "secp256r1"
    parse_p256_jwk({**EXAMPLE_JWK, "use": "sig", "kid": "phone-1", "alg": "ES256"})


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"kty": "RSA"}, "kty must be EC"),
        ({"crv": "P-384"}, "crv must be P-256"),
        ({"x": b64u(b"\x01" * 31)}, "x must decode to 32 bytes"),
        ({"y": b64u(b"\x00" * 31)}, "y must decode to 32 bytes"),
        ({"x": "not base64url!"}, "not base64url"),
        (
            {
                "y": b64u(
                    (int.from_bytes(b64u_decode(EXAMPLE_JWK["y"]), "big") ^ 1).to_bytes(32, "big")
                )
            },
            "not on the P-256 curve",
        ),
        ({"d": "anything"}, "private key member 'd' must not be sent"),
    ],
)
def test_bad_keys_are_rejected_with_reasons(change: dict[str, str], reason: str) -> None:
    with pytest.raises(ValueError, match=reason):
        parse_p256_jwk({**EXAMPLE_JWK, **change})


def test_missing_coordinate_is_rejected() -> None:
    with pytest.raises(ValueError, match="y is required"):
        parse_p256_jwk({"kty": "EC", "crv": "P-256", "x": EXAMPLE_JWK["x"]})


# ---- thumbprints ---------------------------------------------------------------------------


def test_thumbprint_matches_rfc7638_example() -> None:
    assert jwk_thumbprint(RFC7638_RSA_JWK) == RFC7638_THUMBPRINT


def test_ec_thumbprint_recomputed_by_hand() -> None:
    by_hand = (
        '{"crv":"P-256","kty":"EC","x":"' + EXAMPLE_JWK["x"] + '","y":"' + EXAMPLE_JWK["y"] + '"}'
    )
    expected = b64u(hashlib.sha256(by_hand.encode()).digest())
    assert jwk_thumbprint({**EXAMPLE_JWK, "kid": "ignored", "use": "sig"}) == expected
    assert "=" not in expected and len(expected) == 43


def test_thumbprint_rejects_unsupported_or_incomplete_keys() -> None:
    with pytest.raises(ValueError):
        jwk_thumbprint({"kty": "OKP", "crv": "Ed25519", "x": "abc"})
    with pytest.raises(ValueError):
        jwk_thumbprint({"kty": "EC", "crv": "P-256", "x": "abc"})


# ---- signatures: frozen vector ---------------------------------------------------------------

CAPTURE_TEMPLATE: dict[str, Any] = {
    "version": 1,
    "client_capture_id": "6a5b4c3d-2e1f-4a0b-9c8d-7e6f5a4b3c22",
    "election_id": "e3d2c1b0-a9f8-4e7d-8c6b-5a4f3e2d1c77",
    "pu_id": "SIM-00012",
    "image_sha256": hashlib.sha256(b"synthetic result sheet SIM-00012").hexdigest(),
    "typed": {
        "pu_code": "SIM-00012",
        "accredited": 300,
        "total_valid": 292,
        "rejected": 8,
        "total_cast": 300,
    },
    "device_time": "2026-12-14T13:40:01.000000Z",
}


def build_vector() -> dict[str, Any]:
    key = ec.generate_private_key(ec.SECP256R1())
    jwk = jwk_of(key)
    thumbprint = jwk_thumbprint(jwk)
    capture = {**CAPTURE_TEMPLATE, "key_fingerprint": thumbprint}
    message = canonical_json(capture)
    r, s = decode_dss_signature(key.sign(message, ec.ECDSA(hashes.SHA256())))
    low_s = s if s <= P256_ORDER // 2 else P256_ORDER - s
    high_s = P256_ORDER - low_s

    def rs(s_value: int) -> str:
        return b64u(r.to_bytes(32, "big") + s_value.to_bytes(32, "big"))

    return {
        "version": 1,
        "description": (
            "TallyTrail device signature vector: ECDSA P-256 with SHA-256 over the canonical "
            "capture record bytes, signature as 64-byte r||s (low-S) base64url without padding. "
            "signature_high_s is the same signature with s replaced by n - s; it must also verify."
        ),
        "jwk": jwk,
        "thumbprint": thumbprint,
        "capture": capture,
        "message": message.decode("utf-8"),
        "message_sha256": hashlib.sha256(message).hexdigest(),
        "signature": rs(low_s),
        "signature_high_s": rs(high_s),
    }


@pytest.fixture(scope="module")
def vector() -> dict[str, Any]:
    if os.environ.get("UPDATE_DEVICE_VECTOR") == "1":
        VECTOR_PATH.parent.mkdir(parents=True, exist_ok=True)
        VECTOR_PATH.write_text(
            json.dumps(build_vector(), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    data: dict[str, Any] = json.loads(VECTOR_PATH.read_text(encoding="utf-8"))
    return data


def test_vector_is_self_consistent(vector: dict[str, Any]) -> None:
    assert jwk_thumbprint(vector["jwk"]) == vector["thumbprint"]
    assert vector["capture"]["key_fingerprint"] == vector["thumbprint"]
    assert canonical_json(vector["capture"]) == vector["message"].encode("utf-8")
    assert hashlib.sha256(vector["message"].encode()).hexdigest() == vector["message_sha256"]
    s = int.from_bytes(b64u_decode(vector["signature"])[32:], "big")
    assert s <= P256_ORDER // 2, "stored signature must be low-S"


def test_vector_signature_verifies(vector: dict[str, Any]) -> None:
    assert verify_device_signature(vector["jwk"], vector["message"].encode(), vector["signature"])


def test_vector_high_s_variant_also_verifies(vector: dict[str, Any]) -> None:
    high = vector["signature_high_s"]
    assert high != vector["signature"]
    assert verify_device_signature(vector["jwk"], vector["message"].encode(), high)


def test_flipped_bit_in_message_fails(vector: dict[str, Any]) -> None:
    message = bytearray(vector["message"].encode())
    message[10] ^= 0x01
    assert not verify_device_signature(vector["jwk"], bytes(message), vector["signature"])


def test_flipped_bit_in_signature_fails(vector: dict[str, Any]) -> None:
    bad = flip_first_bit(vector["signature"])
    assert not verify_device_signature(vector["jwk"], vector["message"].encode(), bad)


def test_flipped_bit_in_x_fails(vector: dict[str, Any]) -> None:
    jwk = {**vector["jwk"], "x": flip_first_bit(vector["jwk"]["x"])}
    assert not verify_device_signature(jwk, vector["message"].encode(), vector["signature"])


@pytest.mark.parametrize("bad", ["", "abc", "A" * 85, "A" * 87, "not base64url!"])
def test_malformed_signatures_are_false_not_errors(vector: dict[str, Any], bad: str) -> None:
    assert not verify_device_signature(vector["jwk"], vector["message"].encode(), bad)


def test_signature_by_another_key_fails(vector: dict[str, Any]) -> None:
    other = jwk_of(ec.generate_private_key(ec.SECP256R1()))
    assert not verify_device_signature(other, vector["message"].encode(), vector["signature"])
