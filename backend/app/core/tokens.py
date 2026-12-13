"""Access tokens (JWT HS256) and opaque refresh tokens (contract §1.2)."""

import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime

import jwt

from app.core.config import get_settings
from app.core.encoding import b64url_encode, sha256_hex
from app.core.errors import AppError, ErrorCode
from app.core.time import utcnow

ALGORITHM = "HS256"
LEEWAY_SECONDS = 10
CLAIMS = ("sub", "org", "role", "pse", "iat", "exp", "jti")
AUTH_REQUIRED_MESSAGE = "A valid access token is required."


@dataclass(frozen=True)
class TokenSubject:
    """Who the access token is for."""

    user_id: uuid.UUID
    org_id: uuid.UUID
    role: str
    pseudonym: str


@dataclass(frozen=True)
class AccessClaims:
    sub: uuid.UUID
    org: uuid.UUID
    role: str
    pse: str
    iat: int
    exp: int
    jti: str


def _secret() -> str:
    secret = get_settings().jwt_secret
    if secret is None:
        raise RuntimeError("JWT_SECRET is not configured")
    return secret.get_secret_value()


def create_access_token(subject: TokenSubject, now: datetime | None = None) -> tuple[str, int]:
    """Signed access token with exactly the contract claims, and its lifetime in seconds."""
    ttl = get_settings().access_token_ttl_seconds
    issued = int((now or utcnow()).timestamp())
    claims = {
        "sub": str(subject.user_id),
        "org": str(subject.org_id),
        "role": subject.role,
        "pse": subject.pseudonym,
        "iat": issued,
        "exp": issued + ttl,
        "jti": str(uuid.uuid4()),
    }
    return jwt.encode(claims, _secret(), algorithm=ALGORITHM), ttl


def decode_access_token(token: str) -> AccessClaims:
    """Verify signature and expiry (10 s leeway). Any problem raises AppError(AUTH_REQUIRED)."""
    try:
        claims = jwt.decode(
            token,
            _secret(),
            algorithms=[ALGORITHM],
            leeway=LEEWAY_SECONDS,
            options={"require": list(CLAIMS)},
        )
        return AccessClaims(
            sub=uuid.UUID(str(claims["sub"])),
            org=uuid.UUID(str(claims["org"])),
            role=str(claims["role"]),
            pse=str(claims["pse"]),
            iat=int(claims["iat"]),
            exp=int(claims["exp"]),
            jti=str(claims["jti"]),
        )
    except (jwt.PyJWTError, ValueError, TypeError, KeyError) as exc:
        raise AppError(ErrorCode.AUTH_REQUIRED, AUTH_REQUIRED_MESSAGE) from exc


def hash_refresh_token(plain: str) -> str:
    """SHA-256 hex of a refresh token; only this is stored."""
    return sha256_hex(plain.encode("ascii", errors="replace"))


def new_refresh_token() -> tuple[str, str]:
    """A new refresh token (32 random bytes, base64url) and its SHA-256 hex."""
    plain = b64url_encode(secrets.token_bytes(32))
    return plain, hash_refresh_token(plain)
