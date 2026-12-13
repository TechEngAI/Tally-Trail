"""Short-lived signed links (image downloads, export downloads).

JWT HS256 with JWT_SECRET and claims `pur` (purpose), `rid` (resource id), `exp`, `jti`. They are
deliberately distinct from access tokens: an access token lacks `pur`/`rid` and a link token
lacks `sub`/`org`/`role`, so neither decodes as the other.
"""

import uuid
from typing import Literal

import jwt

from app.core.config import get_settings
from app.core.time import utcnow

LinkPurpose = Literal["img", "export"]
ALGORITHM = "HS256"
DEFAULT_TTL_SECONDS = 600
_REQUIRED = ["pur", "rid", "exp", "jti"]


def _secret() -> str:
    secret = get_settings().jwt_secret
    if secret is None:
        raise RuntimeError("JWT_SECRET is not configured")
    return secret.get_secret_value()


def make_link_token(
    purpose: LinkPurpose, resource_id: uuid.UUID, ttl_seconds: int = DEFAULT_TTL_SECONDS
) -> str:
    """A signed token granting access to one resource for `ttl_seconds`."""
    claims = {
        "pur": purpose,
        "rid": str(resource_id),
        "exp": int(utcnow().timestamp()) + ttl_seconds,
        "jti": str(uuid.uuid4()),
    }
    return jwt.encode(claims, _secret(), algorithm=ALGORITHM)


def link_token_allows(token: str | None, purpose: LinkPurpose, resource_id: uuid.UUID) -> bool:
    """True if `token` is valid, unexpired, for `purpose` and for exactly `resource_id`."""
    if not token:
        return False
    try:
        claims = jwt.decode(
            token, _secret(), algorithms=[ALGORITHM], options={"require": _REQUIRED}
        )
    except jwt.PyJWTError:
        return False
    return claims.get("pur") == purpose and claims.get("rid") == str(resource_id)
