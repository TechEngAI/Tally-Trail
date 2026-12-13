"""BE-04: login, tokens, refresh, logout, /me and login rate limits."""

import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

import jwt
import pytest
from argon2 import PasswordHasher
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

from app.core.config import get_settings
from app.core.passwords import verify_secret
from app.db.enums import OrgStatus, OrgType, UserRole
from app.db.models import Assignment, LedgerEntry, Organization, User
from app.services import rate_limit
from tests.db import create_app, get_sessionmaker
from tests.factories import (
    DEFAULT_PASSWORD,
    DEFAULT_PIN,
    auth_header,
    login,
    make_assignment,
    make_device,
    make_election,
    make_org,
    make_user,
)

LOGIN = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"
LOGOUT = "/api/v1/auth/logout"
ME = "/api/v1/me"

# Typed in from docs/api-contract.md §2.1 and §4.
USER_ME_KEYS = {
    "id", "pseudonym", "display_name", "email", "phone", "role", "org", "assignments",
    "active_device",
}  # fmt: skip
ORG_SUMMARY_KEYS = {"id", "name", "type", "status", "party_label"}
ASSIGNMENT_KEYS = {"id", "election_id", "pu_id", "unit", "is_post_freeze", "assigned_at"}
UNIT_KEYS = {"pu_id", "state", "lga", "ward", "registered_voters"}
DEVICE_KEYS = {"id", "key_fingerprint", "registered_at"}
TOKEN_KEYS = {
    "access_token", "token_type", "expires_in", "refresh_token", "refresh_expires_in", "user",
}  # fmt: skip


def client_from(ip: str) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=create_app(), client=(ip, 50000)), base_url="http://test"
    )


async def attempt(client: AsyncClient, identifier: str, secret: str) -> Any:
    return await client.post(LOGIN, json={"identifier": identifier, "secret": secret})


async def bucket_count(bucket: str) -> int:
    async with get_sessionmaker()() as session:
        return await rate_limit.peek(session, bucket, rate_limit.LOGIN_WINDOW_SECONDS)


@pytest.fixture
async def admin() -> User:
    org = await make_org(OrgType.INEC)
    return await make_user(org, UserRole.ORG_ADMIN, email="admin@example.org")


@pytest.fixture
async def officer() -> User:
    org = await make_org(OrgType.PARTY, party_label="B")
    return await make_user(org, UserRole.OFFICER, phone="+2348030000001")


@pytest.fixture
async def other_client() -> AsyncIterator[AsyncClient]:
    async with client_from("10.0.0.99") as c:
        yield c


# ---- login ---------------------------------------------------------------------


async def test_login_with_email_and_password(client: AsyncClient, admin: User) -> None:
    response = await attempt(client, "  Admin@Example.ORG ", DEFAULT_PASSWORD)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == TOKEN_KEYS
    assert body["token_type"] == "Bearer"  # noqa: S105 (token type, not a secret)
    assert body["expires_in"] == 900
    assert body["refresh_expires_in"] == 604800
    user = body["user"]
    assert set(user) == USER_ME_KEYS
    assert set(user["org"]) == ORG_SUMMARY_KEYS
    assert user["pseudonym"] == admin.pseudonym
    assert user["email"] == "admin@example.org"
    assert user["role"] == "ORG_ADMIN"
    assert user["assignments"] == []
    assert user["active_device"] is None


async def test_login_with_phone_and_pin(client: AsyncClient, officer: User) -> None:
    response = await attempt(client, "+234 803 000 0001", DEFAULT_PIN)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == TOKEN_KEYS
    assert body["user"]["role"] == "OFFICER"
    assert body["user"]["phone"] == "+2348030000001"


async def test_wrong_secret_and_unknown_user_give_same_error(
    client: AsyncClient, admin: User
) -> None:
    wrong = await attempt(client, "admin@example.org", "not the password")
    unknown = await attempt(client, "nobody@example.org", DEFAULT_PASSWORD)
    assert wrong.status_code == unknown.status_code == 401
    wrong_error, unknown_error = wrong.json()["error"], unknown.json()["error"]
    assert wrong_error["code"] == unknown_error["code"] == "INVALID_CREDENTIALS"
    assert wrong_error["message"] == unknown_error["message"]


async def test_invalid_identifier_is_validation_failed_and_not_counted(
    client: AsyncClient,
) -> None:
    response = await attempt(client, "08030000001", "whatever")
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_FAILED"
    assert error["details"][0]["field"] == "identifier"
    assert await bucket_count("login:ip:127.0.0.1") == 0


async def test_sixth_failed_login_is_rate_limited_per_identifier(admin: User) -> None:
    # Five failures from five different IPs: only the identifier bucket reaches the limit.
    for i in range(5):
        async with client_from(f"10.0.1.{i}") as c:
            assert (await attempt(c, "admin@example.org", "wrong")).status_code == 401
    async with client_from("10.0.1.200") as c:
        response = await attempt(c, "admin@example.org", DEFAULT_PASSWORD)
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "RATE_LIMITED"
    assert 1 <= int(response.headers["retry-after"]) <= rate_limit.LOGIN_WINDOW_SECONDS


async def test_sixth_failed_login_is_rate_limited_per_ip(client: AsyncClient, admin: User) -> None:
    # Five failures for five different identifiers from one IP: only the IP bucket fills up.
    for i in range(5):
        assert (await attempt(client, f"user{i}@example.org", "wrong")).status_code == 401
    response = await attempt(client, "admin@example.org", DEFAULT_PASSWORD)
    assert response.status_code == 429
    assert "retry-after" in response.headers


@pytest.mark.committing
async def test_failed_count_survives_rollback() -> None:
    bucket = "login:id:rollback@example.org"
    async with get_sessionmaker()() as outer:
        await outer.begin()
        await rate_limit.hit_committed(
            get_sessionmaker(), (bucket,), rate_limit.LOGIN_WINDOW_SECONDS
        )
        await outer.rollback()
    assert await bucket_count(bucket) == 1


@pytest.mark.committing
async def test_failed_login_count_is_committed(client: AsyncClient, admin: User) -> None:
    await attempt(client, "admin@example.org", "wrong")
    assert await bucket_count("login:id:admin@example.org") == 1
    assert await bucket_count("login:ip:127.0.0.1") == 1


async def test_successful_login_resets_identifier_bucket(client: AsyncClient, admin: User) -> None:
    for _ in range(2):
        await attempt(client, "admin@example.org", "wrong")
    await login(client, "admin@example.org", DEFAULT_PASSWORD)
    assert await bucket_count("login:id:admin@example.org") == 0
    assert await bucket_count("login:ip:127.0.0.1") == 2


async def test_pending_org_user_can_log_in(client: AsyncClient) -> None:
    org = await make_org(OrgType.OBSERVER, status=OrgStatus.PENDING)
    await make_user(org, email="pending@example.org")
    body = await login(client, "pending@example.org", DEFAULT_PASSWORD)
    assert body["user"]["org"]["status"] == "PENDING"


async def test_suspended_org_user_gets_account_disabled(client: AsyncClient) -> None:
    org = await make_org(OrgType.OBSERVER, status=OrgStatus.SUSPENDED)
    await make_user(org, email="suspended@example.org")
    response = await attempt(client, "suspended@example.org", DEFAULT_PASSWORD)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_DISABLED"


async def test_inactive_user_gets_account_disabled(client: AsyncClient) -> None:
    org = await make_org()
    await make_user(org, email="inactive@example.org", is_active=False)
    response = await attempt(client, "inactive@example.org", DEFAULT_PASSWORD)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_DISABLED"
    # With a wrong secret the answer is the generic one, so existence does not leak.
    wrong = await attempt(client, "inactive@example.org", "wrong")
    assert wrong.json()["error"]["code"] == "INVALID_CREDENTIALS"


async def test_login_writes_ledger_entry(client: AsyncClient, admin: User) -> None:
    await login(client, "admin@example.org", DEFAULT_PASSWORD)
    async with get_sessionmaker()() as session:
        entries = (await session.execute(select(LedgerEntry))).scalars().all()
    assert len(entries) == 1
    entry = entries[0]
    assert entry.event_type == "LOGIN"
    assert entry.actor == admin.pseudonym
    assert entry.payload == {"user": admin.pseudonym}
    text = str(entry.payload)
    assert DEFAULT_PASSWORD not in text
    assert "admin@example.org" not in text


async def test_failed_login_writes_no_ledger_entry(client: AsyncClient, admin: User) -> None:
    await attempt(client, "admin@example.org", "wrong")
    async with get_sessionmaker()() as session:
        assert (await session.execute(select(LedgerEntry))).first() is None


async def test_login_rehashes_outdated_hash(client: AsyncClient) -> None:
    org = await make_org()
    user = await make_user(org, email="old-hash@example.org")
    weak = PasswordHasher(time_cost=2, memory_cost=4096, parallelism=1).hash(DEFAULT_PASSWORD)
    async with get_sessionmaker()() as session, session.begin():
        await session.execute(update(User).where(User.id == user.id).values(password_hash=weak))
    await login(client, "old-hash@example.org", DEFAULT_PASSWORD)
    async with get_sessionmaker()() as session:
        stored = await session.get(User, user.id)
    assert stored is not None
    assert stored.password_hash != weak
    assert "m=8192,t=1,p=1" in stored.password_hash  # current (test) parameters
    assert verify_secret(stored.password_hash, DEFAULT_PASSWORD)
    assert stored.last_login_at is not None


# ---- tokens --------------------------------------------------------------------


async def test_access_token_claims_are_exactly_the_contract_set(
    client: AsyncClient, admin: User
) -> None:
    tokens = await login(client, "admin@example.org", DEFAULT_PASSWORD)
    claims = jwt.decode(tokens["access_token"], options={"verify_signature": False})
    assert set(claims) == {"sub", "org", "role", "pse", "iat", "exp", "jti"}
    assert claims["sub"] == str(admin.id)
    assert claims["org"] == str(admin.org_id)
    assert claims["role"] == "ORG_ADMIN"
    assert claims["pse"] == admin.pseudonym
    assert claims["exp"] - claims["iat"] == 900
    header = jwt.get_unverified_header(tokens["access_token"])
    assert header["alg"] == "HS256"


def _signed(claims: dict[str, Any]) -> str:
    secret = get_settings().jwt_secret
    assert secret is not None
    return jwt.encode(claims, secret.get_secret_value(), algorithm="HS256")


async def test_expired_access_token_gives_auth_required(client: AsyncClient, admin: User) -> None:
    now = int(time.time())
    token = _signed(
        {
            "sub": str(admin.id),
            "org": str(admin.org_id),
            "role": "ORG_ADMIN",
            "pse": admin.pseudonym,
            "iat": now - 1000,
            "exp": now - 60,
            "jti": str(uuid.uuid4()),
        }  # fmt: skip
    )
    response = await client.get(ME, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_REQUIRED"


async def test_tampered_token_gives_auth_required(client: AsyncClient, admin: User) -> None:
    tokens = await login(client, "admin@example.org", DEFAULT_PASSWORD)
    token = tokens["access_token"]
    tampered = token[:-2] + ("AA" if token[-2:] != "AA" else "BB")
    for bad in (tampered, "not-a-jwt", ""):
        response = await client.get(ME, headers={"Authorization": f"Bearer {bad}"})
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "AUTH_REQUIRED"


async def test_missing_token_gives_auth_required(client: AsyncClient) -> None:
    response = await client.get(ME)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_REQUIRED"


async def test_deactivated_user_with_valid_token_is_refused(
    client: AsyncClient, admin: User
) -> None:
    tokens = await login(client, "admin@example.org", DEFAULT_PASSWORD)
    assert (await client.get(ME, headers=auth_header(tokens))).status_code == 200
    async with get_sessionmaker()() as session, session.begin():
        await session.execute(update(User).where(User.id == admin.id).values(is_active=False))
    response = await client.get(ME, headers=auth_header(tokens))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_DISABLED"


# ---- refresh -------------------------------------------------------------------


async def test_refresh_rotates_token(client: AsyncClient, admin: User) -> None:
    first = await login(client, "admin@example.org", DEFAULT_PASSWORD)
    response = await client.post(REFRESH, json={"refresh_token": first["refresh_token"]})
    assert response.status_code == 200, response.text
    second = response.json()
    assert set(second) == TOKEN_KEYS
    assert second["refresh_token"] != first["refresh_token"]
    assert (await client.get(ME, headers=auth_header(second))).status_code == 200

    third = await client.post(REFRESH, json={"refresh_token": second["refresh_token"]})
    assert third.status_code == 200
    old = await client.post(REFRESH, json={"refresh_token": first["refresh_token"]})
    assert old.status_code == 401
    assert old.json()["error"]["code"] == "REFRESH_INVALID"


async def test_refresh_reuse_revokes_all_tokens(client: AsyncClient, admin: User) -> None:
    phone_session = await login(client, "admin@example.org", DEFAULT_PASSWORD)
    laptop_session = await login(client, "admin@example.org", DEFAULT_PASSWORD)
    rotated = await client.post(REFRESH, json={"refresh_token": phone_session["refresh_token"]})
    assert rotated.status_code == 200

    reuse = await client.post(REFRESH, json={"refresh_token": phone_session["refresh_token"]})
    assert reuse.status_code == 401
    assert reuse.json()["error"]["code"] == "REFRESH_INVALID"
    for token in (rotated.json()["refresh_token"], laptop_session["refresh_token"]):
        response = await client.post(REFRESH, json={"refresh_token": token})
        assert response.status_code == 401, "reuse must revoke every live token"


async def test_unknown_refresh_token_is_refresh_invalid(client: AsyncClient) -> None:
    response = await client.post(REFRESH, json={"refresh_token": "Zm9vYmFy"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "REFRESH_INVALID"


async def test_refresh_for_suspended_org_is_account_disabled(
    client: AsyncClient, admin: User
) -> None:
    tokens = await login(client, "admin@example.org", DEFAULT_PASSWORD)
    async with get_sessionmaker()() as session, session.begin():
        await session.execute(
            update(Organization)
            .where(Organization.id == admin.org_id)
            .values(status=OrgStatus.SUSPENDED)
        )
    response = await client.post(REFRESH, json={"refresh_token": tokens["refresh_token"]})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_DISABLED"


# ---- logout (public since contract v1.1: holding the refresh token is the authority) -------


def _expired_access_token(user: User) -> str:
    now = int(time.time())
    return _signed(
        {
            "sub": str(user.id),
            "org": str(user.org_id),
            "role": user.role.value,
            "pse": user.pseudonym,
            "iat": now - 1000,
            "exp": now - 60,
            "jti": str(uuid.uuid4()),
        }
    )


async def test_logout_without_access_token_revokes_refresh_token(
    client: AsyncClient, admin: User
) -> None:
    tokens = await login(client, "admin@example.org", DEFAULT_PASSWORD)
    response = await client.post(LOGOUT, json={"refresh_token": tokens["refresh_token"]})
    assert response.status_code == 204
    assert response.content == b""
    after = await client.post(REFRESH, json={"refresh_token": tokens["refresh_token"]})
    assert after.status_code == 401
    assert after.json()["error"]["code"] == "REFRESH_INVALID"


async def test_logout_with_expired_access_token_works(client: AsyncClient, admin: User) -> None:
    tokens = await login(client, "admin@example.org", DEFAULT_PASSWORD)
    expired = {"Authorization": f"Bearer {_expired_access_token(admin)}"}
    assert (await client.get(ME, headers=expired)).status_code == 401
    response = await client.post(
        LOGOUT, json={"refresh_token": tokens["refresh_token"]}, headers=expired
    )
    assert response.status_code == 204
    after = await client.post(REFRESH, json={"refresh_token": tokens["refresh_token"]})
    assert after.status_code == 401


async def test_logout_with_unknown_token_returns_204(client: AsyncClient) -> None:
    response = await client.post(LOGOUT, json={"refresh_token": "unknown-token"})
    assert response.status_code == 204


async def test_logout_with_already_revoked_token_returns_204(
    client: AsyncClient, admin: User
) -> None:
    tokens = await login(client, "admin@example.org", DEFAULT_PASSWORD)
    for _ in range(2):
        response = await client.post(LOGOUT, json={"refresh_token": tokens["refresh_token"]})
        assert response.status_code == 204


async def test_logout_holding_the_token_is_enough(
    client: AsyncClient, admin: User, officer: User
) -> None:
    # Whoever holds a refresh token may revoke it, with or without anyone's access token.
    admin_tokens = await login(client, "admin@example.org", DEFAULT_PASSWORD)
    officer_tokens = await login(client, "+2348030000001", DEFAULT_PIN)
    response = await client.post(
        LOGOUT,
        json={"refresh_token": officer_tokens["refresh_token"]},
        headers=auth_header(admin_tokens),
    )
    assert response.status_code == 204
    revoked = await client.post(REFRESH, json={"refresh_token": officer_tokens["refresh_token"]})
    assert revoked.status_code == 401


async def test_logout_writes_no_ledger_entry(client: AsyncClient, admin: User) -> None:
    tokens = await login(client, "admin@example.org", DEFAULT_PASSWORD)
    await client.post(LOGOUT, json={"refresh_token": tokens["refresh_token"]})
    async with get_sessionmaker()() as session:
        events = (await session.execute(select(LedgerEntry.event_type))).scalars().all()
    assert events == ["LOGIN"]


# ---- /me -----------------------------------------------------------------------


async def test_me_returns_assignments_and_active_device_for_officer(
    client: AsyncClient, officer: User
) -> None:
    election = await make_election()
    assignment = await make_assignment(officer, "SIM-00012", election)
    revoked = await make_assignment(officer, "SIM-00013", election)
    async with get_sessionmaker()() as session, session.begin():
        await session.execute(
            update(Assignment)
            .where(Assignment.id == revoked.id)
            .values(revoked_at=revoked.assigned_at)
        )
    device = await make_device(officer)

    tokens = await login(client, "+2348030000001", DEFAULT_PIN)
    response = await client.get(ME, headers=auth_header(tokens))
    assert response.status_code == 200
    me = response.json()
    assert set(me) == USER_ME_KEYS
    assert [a["id"] for a in me["assignments"]] == [str(assignment.id)]
    item = me["assignments"][0]
    assert set(item) == ASSIGNMENT_KEYS
    assert set(item["unit"]) == UNIT_KEYS
    assert item["unit"]["pu_id"] == "SIM-00012"
    assert item["election_id"] == str(election.id)
    assert item["assigned_at"].endswith("Z") and len(item["assigned_at"]) == 27
    assert set(me["active_device"]) == DEVICE_KEYS
    assert me["active_device"]["key_fingerprint"] == device.key_fingerprint


async def test_me_for_admin_has_empty_assignments(client: AsyncClient, admin: User) -> None:
    tokens = await login(client, "admin@example.org", DEFAULT_PASSWORD)
    me = (await client.get(ME, headers=auth_header(tokens))).json()
    assert me["assignments"] == []
    assert me["active_device"] is None
    assert me["org"]["type"] == "INEC"
    assert me["org"]["party_label"] is None


async def test_login_body_user_matches_me(client: AsyncClient, officer: User) -> None:
    election = await make_election()
    await make_assignment(officer, "SIM-00012", election)
    tokens = await login(client, "+2348030000001", DEFAULT_PIN)
    me = (await client.get(ME, headers=auth_header(tokens))).json()
    assert tokens["user"] == me
