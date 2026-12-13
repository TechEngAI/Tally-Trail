import uuid
from datetime import UTC, datetime

import pytest

from app.core.errors import AppError
from app.core.passwords import DUMMY_HASH, hash_secret, needs_rehash, verify_secret
from app.core.time import utcnow
from app.core.tokens import (
    TokenSubject,
    create_access_token,
    decode_access_token,
    hash_refresh_token,
    new_refresh_token,
)
from app.services.identity import normalise_identifier
from app.services.rate_limit import retry_after, window_start

# ---- identifiers ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "kind", "value"),
    [
        ("  Amina@Example.COM ", "email", "amina@example.com"),
        ("+2348030000001", "phone", "+2348030000001"),
        (" +234 803 000 0001 ", "phone", "+2348030000001"),
    ],
)
def test_identifier_is_normalised(raw: str, kind: str, value: str) -> None:
    identifier = normalise_identifier(raw)
    assert (identifier.kind, identifier.value) == (kind, value)


@pytest.mark.parametrize("raw", ["08030000001", "+0123456789", "amina@", "a@b", "+234-803", ""])
def test_invalid_identifier_is_validation_failed(raw: str) -> None:
    with pytest.raises(AppError) as excinfo:
        normalise_identifier(raw)
    assert excinfo.value.code == "VALIDATION_FAILED"
    assert excinfo.value.details is not None
    assert excinfo.value.details[0]["field"] == "identifier"


# ---- passwords -----------------------------------------------------------------


def test_hash_and_verify() -> None:
    hashed = hash_secret("482913")
    assert hashed.startswith("$argon2id$")
    assert "m=65536,t=3,p=2" in hashed
    assert verify_secret(hashed, "482913")
    assert not verify_secret(hashed, "482914")
    assert not needs_rehash(hashed)


def test_verify_never_raises_on_garbage() -> None:
    assert not verify_secret("not-a-hash", "x")
    assert not verify_secret(DUMMY_HASH, "anything")
    assert needs_rehash("not-a-hash")


# ---- tokens --------------------------------------------------------------------


def test_access_token_round_trip() -> None:
    subject = TokenSubject(uuid.uuid4(), uuid.uuid4(), "OFFICER", "OFF-3a9c1f")
    token, expires_in = create_access_token(subject)
    assert expires_in == 900
    claims = decode_access_token(token)
    assert (claims.sub, claims.org, claims.role, claims.pse) == (
        subject.user_id,
        subject.org_id,
        "OFFICER",
        "OFF-3a9c1f",
    )
    assert claims.exp - claims.iat == 900


def test_token_within_leeway_is_accepted() -> None:
    subject = TokenSubject(uuid.uuid4(), uuid.uuid4(), "ORG_ADMIN", "ADM-77b2e0")
    issued = datetime.fromtimestamp(utcnow().timestamp() - 905, UTC)  # expired 5 s ago
    token, _ = create_access_token(subject, now=issued)
    assert decode_access_token(token).pse == "ADM-77b2e0"


def test_refresh_tokens_are_random_and_only_hash_kept() -> None:
    plain1, hash1 = new_refresh_token()
    plain2, _ = new_refresh_token()
    assert plain1 != plain2
    assert len(plain1) == 43  # 32 bytes base64url without padding
    assert hash1 == hash_refresh_token(plain1)
    assert len(hash1) == 64


# ---- rate-limit windows --------------------------------------------------------


def test_window_start_and_retry_after() -> None:
    now = datetime(2026, 12, 14, 9, 7, 30, tzinfo=UTC)
    assert window_start(900, now) == datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
    assert retry_after(900, now) == 450
    edge = datetime(2026, 12, 14, 9, 14, 59, 900000, tzinfo=UTC)
    assert retry_after(900, edge) == 1
