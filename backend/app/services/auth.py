"""Login, token refresh, logout, the request principal and the caller's own profile."""

import asyncio
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.core.passwords import DUMMY_HASH, hash_secret, needs_rehash, verify_secret
from app.core.time import utcnow
from app.core.tokens import (
    AUTH_REQUIRED_MESSAGE,
    TokenSubject,
    create_access_token,
    decode_access_token,
    hash_refresh_token,
    new_refresh_token,
)
from app.db.enums import OrgStatus, OrgType, UserRole
from app.db.models import Assignment, Device, Organization, PollingUnit, User
from app.ledger import EventType
from app.ledger import append as ledger_append
from app.repositories import devices as devices_repo
from app.repositories import refresh_tokens as tokens_repo
from app.repositories import users as users_repo
from app.services import rate_limit
from app.services.identity import normalise_identifier

INVALID_CREDENTIALS_MESSAGE = "The identifier or secret is incorrect."
RATE_LIMITED_MESSAGE = "Too many failed login attempts. Try again later."
ACCOUNT_DISABLED_MESSAGE = "This account is disabled."
REFRESH_INVALID_MESSAGE = "The refresh token is not valid."


@dataclass(frozen=True)
class Principal:
    """The authenticated caller, loaded from the database on every request."""

    user_id: uuid.UUID
    org_id: uuid.UUID
    org_type: OrgType
    org_status: OrgStatus
    role: UserRole
    pseudonym: str


@dataclass(frozen=True)
class UserProfile:
    """Everything GET /me shows about the caller."""

    user: User
    org: Organization
    assignments: list[tuple[Assignment, PollingUnit]]
    device: Device | None


@dataclass(frozen=True)
class AuthResult:
    access_token: str
    expires_in: int
    refresh_token: str
    refresh_expires_in: int
    profile: UserProfile


def _ensure_enabled(user: User, org: Organization) -> None:
    if not user.is_active or org.status == OrgStatus.SUSPENDED:
        raise AppError(ErrorCode.ACCOUNT_DISABLED, ACCOUNT_DISABLED_MESSAGE)


async def _profile(session: AsyncSession, user: User, org: Organization) -> UserProfile:
    assignments = await users_repo.active_assignments(session, user.id)
    device = await devices_repo.get_active_for_user(session, user.id)
    return UserProfile(user=user, org=org, assignments=assignments, device=device)


async def issue_tokens(
    session: AsyncSession, user: User, org: Organization, now: datetime
) -> AuthResult:
    """Access token, a new refresh-token row (in the caller's transaction) and the profile."""
    settings = get_settings()
    access, expires_in = create_access_token(
        TokenSubject(user.id, org.id, user.role.value, user.pseudonym), now
    )
    plain, token_hash = new_refresh_token()
    refresh_ttl = settings.refresh_token_ttl_seconds
    await tokens_repo.insert(session, user.id, token_hash, now + timedelta(seconds=refresh_ttl))
    return AuthResult(
        access_token=access,
        expires_in=expires_in,
        refresh_token=plain,
        refresh_expires_in=refresh_ttl,
        profile=await _profile(session, user, org),
    )


async def load_principal(session: AsyncSession, token: str) -> Principal:
    """Decode the access token and load the caller from the database.

    Raises AUTH_REQUIRED (bad token, unknown user) or ACCOUNT_DISABLED (inactive, suspended org).
    """
    claims = decode_access_token(token)
    async with session.begin():
        found = await users_repo.get_with_org(session, claims.sub)
    if found is None:
        raise AppError(ErrorCode.AUTH_REQUIRED, AUTH_REQUIRED_MESSAGE)
    user, org = found
    _ensure_enabled(user, org)
    return Principal(user.id, org.id, org.type, org.status, user.role, user.pseudonym)


async def login(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    raw_identifier: str,
    secret: str,
    client_ip: str,
) -> AuthResult:
    """Log in with email or phone plus password or PIN.

    Raises VALIDATION_FAILED, RATE_LIMITED, INVALID_CREDENTIALS or ACCOUNT_DISABLED.
    """
    identifier = normalise_identifier(raw_identifier)
    id_bucket, ip_bucket = rate_limit.login_buckets(identifier.value, client_ip)
    window = rate_limit.LOGIN_WINDOW_SECONDS

    async with session.begin():
        failures = max(
            await rate_limit.peek(session, id_bucket, window),
            await rate_limit.peek(session, ip_bucket, window),
        )
        if failures >= rate_limit.LOGIN_MAX_FAILURES:
            raise AppError(
                ErrorCode.RATE_LIMITED,
                RATE_LIMITED_MESSAGE,
                headers={"Retry-After": str(rate_limit.retry_after(window))},
            )
        if identifier.kind == "email":
            found = await users_repo.find_by_email(session, identifier.value)
        else:
            found = await users_repo.find_by_phone(session, identifier.value)

    # Always run one Argon2 verification so timing does not reveal unknown accounts.
    stored_hash = found[0].password_hash if found else DUMMY_HASH
    secret_ok = await asyncio.to_thread(verify_secret, stored_hash, secret)
    if found is None or not secret_ok:
        await rate_limit.hit_committed(session_factory, (id_bucket, ip_bucket), window)
        raise AppError(ErrorCode.INVALID_CREDENTIALS, INVALID_CREDENTIALS_MESSAGE)

    user, org = found
    _ensure_enabled(user, org)  # only after a correct secret, so it never leaks existence

    new_hash = None
    if needs_rehash(user.password_hash):
        new_hash = await asyncio.to_thread(hash_secret, secret)
    now = utcnow()
    async with session.begin():
        await users_repo.record_login(session, user.id, now, new_hash)
        result = await issue_tokens(session, user, org, now)
        await ledger_append(session, EventType.LOGIN, user.pseudonym, {"user": user.pseudonym})
    await rate_limit.reset_committed(session_factory, id_bucket, window)
    return result


async def refresh(session: AsyncSession, plain_token: str) -> AuthResult:
    """Rotate a refresh token: revoke it and issue a new pair.

    Reusing a revoked token revokes all of the user's live tokens. Raises REFRESH_INVALID or
    ACCOUNT_DISABLED.
    """
    token_hash = hash_refresh_token(plain_token)
    now = utcnow()
    reuse_detected = False
    async with session.begin():
        token = await tokens_repo.get_by_hash_for_update(session, token_hash)
        if token is None or token.expires_at <= now:
            raise AppError(ErrorCode.REFRESH_INVALID, REFRESH_INVALID_MESSAGE)
        if token.revoked_at is not None:
            await tokens_repo.revoke_all_live(session, token.user_id, now)
            reuse_detected = True
        else:
            found = await users_repo.get_with_org(session, token.user_id)
            if found is None:
                raise AppError(ErrorCode.REFRESH_INVALID, REFRESH_INVALID_MESSAGE)
            user, org = found
            _ensure_enabled(user, org)
            await tokens_repo.revoke(session, token.id, now)
            result = await issue_tokens(session, user, org, now)
    if reuse_detected:  # the revocations above are committed before refusing
        raise AppError(ErrorCode.REFRESH_INVALID, REFRESH_INVALID_MESSAGE)
    return result


async def logout(session: AsyncSession, plain_token: str) -> None:
    """Revoke the refresh token if it is live. Holding the token is the authority (contract
    v1.1 §4). Unknown, expired or already revoked tokens are ignored; never raises for them."""
    async with session.begin():
        await tokens_repo.revoke_live(session, hash_refresh_token(plain_token), utcnow())


async def get_profile(session: AsyncSession, principal: Principal) -> UserProfile:
    """The caller's own profile: org, active assignments and active device."""
    async with session.begin():
        found = await users_repo.get_with_org(session, principal.user_id)
        if found is None:
            raise AppError(ErrorCode.AUTH_REQUIRED, AUTH_REQUIRED_MESSAGE)
        user, org = found
        return await _profile(session, user, org)
