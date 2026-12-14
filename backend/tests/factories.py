"""Test factories: insert rows directly (ORM) in their own committed sessions.

Reused by later tasks.
"""

import secrets
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any, Literal

from httpx import AsyncClient

from app.core.ids import new_pseudonym
from app.core.passwords import hash_secret
from app.core.time import utcnow
from app.db.enums import InviteStatus, OrgStatus, OrgType, UserRole
from app.db.models import Assignment, Device, Election, Invite, Organization, User
from tests.db import get_sessionmaker

DEFAULT_PASSWORD = "correct horse battery staple"  # noqa: S105 (test value)
DEFAULT_PIN = "482913"


def future_polls_open(days: int = 30) -> datetime:
    """07:30 UTC, `days` from now: an election that has not reached its roster freeze."""
    return (utcnow() + timedelta(days=days)).replace(hour=7, minute=30, second=0, microsecond=0)


@lru_cache
def _hash(secret: str) -> str:
    # Argon2id is slow by design; hash each distinct test secret once per session.
    return hash_secret(secret)


async def _save(*rows: Any) -> None:
    async with get_sessionmaker()() as session, session.begin():
        session.add_all(rows)


async def make_org(
    org_type: OrgType = OrgType.INEC,
    status: OrgStatus = OrgStatus.APPROVED,
    party_label: str | None = None,
    name: str | None = None,
) -> Organization:
    if org_type == OrgType.PARTY and party_label is None:
        party_label = "A"
    org = Organization(
        name=name or f"{org_type.value.title()} Org {secrets.token_hex(3)}",
        type=org_type,
        status=status,
        party_label=party_label,
    )
    await _save(org)
    return org


async def make_user(
    org: Organization,
    role: UserRole = UserRole.ORG_ADMIN,
    email: str | None = None,
    phone: str | None = None,
    secret: str | None = None,
    display_name: str = "Test Person",
    is_active: bool = True,
) -> User:
    if email is None and phone is None:
        if role == UserRole.OFFICER:
            phone = f"+23480{secrets.randbelow(10**8):08d}"
        else:
            email = f"user-{secrets.token_hex(4)}@example.org"
    if secret is None:
        secret = DEFAULT_PIN if role == UserRole.OFFICER else DEFAULT_PASSWORD
    user = User(
        org_id=org.id,
        role=role,
        email=email,
        phone=phone,
        display_name=display_name,
        pseudonym=new_pseudonym("OFF" if role == UserRole.OFFICER else "ADM"),
        password_hash=_hash(secret),
        is_active=is_active,
    )
    await _save(user)
    return user


ElectionPhaseName = Literal["BEFORE_FREEZE", "FROZEN", "POLLING", "CLOSED"]


async def make_election(
    polls_open_at: datetime | None = None,
    hours_open: int = 6,
    freeze_hours_before: int = 48,
    name: str = "Demo Governorship Election 2026",
    phase: ElectionPhaseName | None = None,
) -> Election:
    """An election 30 days ahead (or at `polls_open_at`), or, with `phase`, times around utcnow()
    so that the election is in that phase now (each boundary at least an hour away)."""
    if polls_open_at is None:
        polls_open_at = future_polls_open()
    if phase is not None:
        now = utcnow()
        open_offset = {
            "BEFORE_FREEZE": timedelta(hours=freeze_hours_before + 1),
            "FROZEN": timedelta(hours=1),
            "POLLING": -timedelta(hours=1),
            "CLOSED": -timedelta(hours=hours_open + 1),
        }[phase]
        polls_open_at = now + open_offset
    election = Election(
        name=name,
        polls_open_at=polls_open_at,
        polls_close_at=polls_open_at + timedelta(hours=hours_open),
        roster_freeze_at=polls_open_at - timedelta(hours=freeze_hours_before),
    )
    await _save(election)
    return election


async def make_assignment(
    user: User, pu_id: str, election: Election, is_post_freeze: bool = False
) -> Assignment:
    """Accepted invite (proposed and approved by two new admins of the user's org) + assignment."""
    async with get_sessionmaker()() as session:
        org = await session.get(Organization, user.org_id)
    assert org is not None
    proposer = await make_user(org, UserRole.ORG_ADMIN)
    approver = await make_user(org, UserRole.ORG_ADMIN)
    now = utcnow()
    invite = Invite(
        election_id=election.id,
        org_id=org.id,
        role=UserRole.OFFICER,
        invitee_name=user.display_name,
        invitee_phone=user.phone or "+2348030000001",
        invitee_email=user.email,
        pu_id=pu_id,
        code_hash=secrets.token_hex(32),
        status=InviteStatus.ACCEPTED,
        proposed_by=proposer.id,
        approved_by=approver.id,
        approved_at=now,
        is_post_freeze=is_post_freeze,
        reason="Emergency replacement officer" if is_post_freeze else None,
        expires_at=now + timedelta(hours=48),
        accepted_user=user.id,
        accepted_at=now,
    )
    await _save(invite)
    assignment = Assignment(
        election_id=election.id,
        org_id=org.id,
        user_id=user.id,
        pu_id=pu_id,
        invite_id=invite.id,
        is_post_freeze=is_post_freeze,
    )
    await _save(assignment)
    return assignment


async def make_device(
    user: User, fingerprint: str | None = None, public_key_jwk: dict[str, str] | None = None
) -> Device:
    """A device row; pass a real JWK and its thumbprint when signatures must verify."""
    device = Device(
        user_id=user.id,
        public_key_jwk=public_key_jwk or {"kty": "EC", "crv": "P-256", "x": "x", "y": "y"},
        key_fingerprint=fingerprint or secrets.token_urlsafe(32),
    )
    await _save(device)
    return device


async def login(client: AsyncClient, identifier: str, secret: str) -> dict[str, Any]:
    """POST /auth/login and return the JSON body (asserts 200)."""
    response = await client.post(
        "/api/v1/auth/login", json={"identifier": identifier, "secret": secret}
    )
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def auth_header(tokens: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


async def make_platform_admin(email: str | None = None) -> User:
    """A PLATFORM_ADMIN in the PLATFORM organisation (created per call)."""
    org = await make_org(OrgType.PLATFORM, status=OrgStatus.APPROVED)
    return await make_user(org, UserRole.PLATFORM_ADMIN, email=email)
