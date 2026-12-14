"""BE-08b: a platform admin approves an org's second-admin invite (contract v1.6 §7)."""

import uuid
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update

from app.core.time import utcnow
from app.db.enums import InviteStatus, OrgType, UserRole
from app.db.models import Invite, LedgerEntry, Organization, User
from tests.db import get_sessionmaker
from tests.factories import (
    DEFAULT_PASSWORD,
    auth_header,
    login,
    make_election,
    make_org,
    make_platform_admin,
    make_user,
)

ORG_INVITES = "/api/v1/org/invites"
PLATFORM_INVITES = "/api/v1/platform/invites"
ACCEPT = "/api/v1/invites/accept"


class SoloOrg:
    """An approved org with exactly one admin (as POST /orgs/requests leaves it)."""

    def __init__(self, org: Organization, admin: User, headers: dict[str, str]) -> None:
        self.org, self.admin, self.headers = org, admin, headers


async def make_solo_org(client: AsyncClient, org_type: OrgType = OrgType.OBSERVER) -> SoloOrg:
    org = await make_org(org_type)
    admin = await make_user(org, UserRole.ORG_ADMIN)
    headers = auth_header(await login(client, admin.email or "", DEFAULT_PASSWORD))
    return SoloOrg(org, admin, headers)


@pytest.fixture
async def solo(client: AsyncClient) -> SoloOrg:
    return await make_solo_org(client)


@pytest.fixture
async def platform(client: AsyncClient) -> dict[str, str]:
    admin = await make_platform_admin()
    return auth_header(await login(client, admin.email or "", DEFAULT_PASSWORD))


def admin_body(email: str | None = None) -> dict[str, Any]:
    return {
        "role": "ORG_ADMIN",
        "invitee_name": "Tunde Okafor",
        "invitee_email": email or f"second-{uuid.uuid4().hex[:8]}@example.org",
        "invitee_phone": None,
        "reason": None,
    }


async def propose(client: AsyncClient, headers: dict[str, str], body: dict[str, Any]) -> str:
    response = await client.post(ORG_INVITES, json=body, headers=headers)
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def error_code(response: Any) -> str:
    return str(response.json()["error"]["code"])


async def active_admins(org_id: uuid.UUID) -> int:
    async with get_sessionmaker()() as session:
        count = await session.scalar(
            select(func.count())
            .select_from(User)
            .where(User.org_id == org_id, User.role == UserRole.ORG_ADMIN, User.is_active)
        )
    return int(count or 0)


async def approvals() -> list[LedgerEntry]:
    async with get_sessionmaker()() as session:
        rows = await session.scalars(
            select(LedgerEntry)
            .where(LedgerEntry.event_type == "INVITE_APPROVED")
            .order_by(LedgerEntry.seq)
        )
        return list(rows)


# ---- approve -----------------------------------------------------------------------------------


async def test_platform_approves_first_second_admin_invite(
    client: AsyncClient, solo: SoloOrg, platform: dict[str, str]
) -> None:
    invite_id = await propose(client, solo.headers, admin_body("tunde@example.org"))

    # The only admin cannot approve their own proposal: this is the deadlock being fixed.
    own = await client.post(f"{ORG_INVITES}/{invite_id}/approve", headers=solo.headers)
    assert error_code(own) == "SAME_APPROVER"

    response = await client.post(f"{PLATFORM_INVITES}/{invite_id}/approve", headers=platform)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"invite", "one_time_code"}
    assert body["invite"]["status"] == "APPROVED"
    assert body["invite"]["approved_by"].startswith("ADM-")
    code = body["one_time_code"]

    # The code is returned once: it never appears in a later read.
    listed = await client.get(ORG_INVITES, headers=solo.headers)
    assert code not in listed.text
    again = await client.post(f"{PLATFORM_INVITES}/{invite_id}/approve", headers=platform)
    assert error_code(again) == "INVITE_NOT_APPROVABLE"

    accepted = await client.post(ACCEPT, json={"code": code, "secret": "tunde-password-1"})
    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["user"]["role"] == "ORG_ADMIN"
    assert await active_admins(solo.org.id) == 2


async def test_platform_approval_ledger_entry_says_via_platform_and_has_no_code(
    client: AsyncClient, solo: SoloOrg, platform: dict[str, str]
) -> None:
    invite_id = await propose(client, solo.headers, admin_body())
    response = await client.post(f"{PLATFORM_INVITES}/{invite_id}/approve", headers=platform)
    code = response.json()["one_time_code"]

    [entry] = await approvals()
    assert entry.payload == {"invite_id": invite_id, "is_post_freeze": False, "via": "platform"}
    assert entry.actor == response.json()["invite"]["approved_by"]
    assert entry.actor.startswith("ADM-")
    assert code not in str(entry.payload)


async def test_platform_cannot_approve_officer_invite(
    client: AsyncClient, solo: SoloOrg, platform: dict[str, str]
) -> None:
    election = await make_election(phase="BEFORE_FREEZE")
    officer = {
        "role": "OFFICER",
        "election_id": str(election.id),
        "invitee_name": "Amina Bello",
        "invitee_email": None,
        "invitee_phone": "+2348030000991",
        "pu_id": "SIM-00012",
        "reason": None,
    }
    invite_id = await propose(client, solo.headers, officer)
    response = await client.post(f"{PLATFORM_INVITES}/{invite_id}/approve", headers=platform)
    assert response.status_code == 403
    assert error_code(response) == "FORBIDDEN"
    assert await approvals() == []


async def test_platform_cannot_approve_when_org_has_two_admins(
    client: AsyncClient, solo: SoloOrg, platform: dict[str, str]
) -> None:
    invite_id = await propose(client, solo.headers, admin_body())
    await make_user(solo.org, UserRole.ORG_ADMIN)  # a second admin already exists

    response = await client.post(f"{PLATFORM_INVITES}/{invite_id}/approve", headers=platform)
    assert response.status_code == 403
    assert error_code(response) == "FORBIDDEN"
    assert await approvals() == []


async def test_inactive_admin_does_not_count(
    client: AsyncClient, solo: SoloOrg, platform: dict[str, str]
) -> None:
    invite_id = await propose(client, solo.headers, admin_body())
    await make_user(solo.org, UserRole.ORG_ADMIN, is_active=False)
    response = await client.post(f"{PLATFORM_INVITES}/{invite_id}/approve", headers=platform)
    assert response.status_code == 200, response.text


async def test_platform_approve_unknown_invite_is_not_found(
    client: AsyncClient, platform: dict[str, str]
) -> None:
    response = await client.post(f"{PLATFORM_INVITES}/{uuid.uuid4()}/approve", headers=platform)
    assert response.status_code == 404
    assert error_code(response) == "NOT_FOUND"


async def test_platform_approve_expired_invite_is_not_approvable_and_persisted(
    client: AsyncClient, solo: SoloOrg, platform: dict[str, str]
) -> None:
    invite_id = await propose(client, solo.headers, admin_body())
    async with get_sessionmaker()() as session, session.begin():
        await session.execute(
            update(Invite)
            .where(Invite.id == uuid.UUID(invite_id))
            .values(expires_at=utcnow() - timedelta(minutes=1))
        )
    response = await client.post(f"{PLATFORM_INVITES}/{invite_id}/approve", headers=platform)
    assert error_code(response) == "INVITE_NOT_APPROVABLE"
    async with get_sessionmaker()() as session:
        invite = await session.get(Invite, uuid.UUID(invite_id))
        assert invite is not None and invite.status == InviteStatus.EXPIRED


async def test_org_admin_cannot_use_platform_routes(client: AsyncClient, solo: SoloOrg) -> None:
    invite_id = await propose(client, solo.headers, admin_body())
    approve = await client.post(f"{PLATFORM_INVITES}/{invite_id}/approve", headers=solo.headers)
    listed = await client.get(PLATFORM_INVITES, headers=solo.headers)
    assert (approve.status_code, listed.status_code) == (403, 403)


# ---- list --------------------------------------------------------------------------------------


async def test_platform_invites_list_shows_only_qualifying_invites(
    client: AsyncClient, platform: dict[str, str]
) -> None:
    qualifying = await make_solo_org(client)
    wanted = await propose(client, qualifying.headers, admin_body())

    two_admins = await make_solo_org(client, OrgType.INEC)
    await make_user(two_admins.org, UserRole.ORG_ADMIN)
    not_solo = await propose(client, two_admins.headers, admin_body())

    election = await make_election(phase="BEFORE_FREEZE")
    officer_invite = await propose(
        client,
        qualifying.headers,
        {
            "role": "OFFICER",
            "election_id": str(election.id),
            "invitee_name": "Amina Bello",
            "invitee_email": None,
            "invitee_phone": "+2348030000992",
            "pu_id": "SIM-00012",
            "reason": None,
        },
    )

    other = await make_solo_org(client, OrgType.PARTY)
    expired = await propose(client, other.headers, admin_body())
    async with get_sessionmaker()() as session, session.begin():
        await session.execute(
            update(Invite)
            .where(Invite.id == uuid.UUID(expired))
            .values(expires_at=utcnow() - timedelta(minutes=1))
        )

    response = await client.get(PLATFORM_INVITES, headers=platform)
    assert response.status_code == 200, response.text
    body = response.json()
    ids = [item["id"] for item in body["items"]]
    assert ids == [wanted]
    assert not_solo not in ids and officer_invite not in ids and expired not in ids
    assert body["next_cursor"] is None
    assert body["items"][0]["role"] == "ORG_ADMIN"
    assert body["items"][0]["status"] == "PROPOSED"

    with_role = await client.get(PLATFORM_INVITES, params={"role": "ORG_ADMIN"}, headers=platform)
    assert [item["id"] for item in with_role.json()["items"]] == [wanted]
    expired_list = await client.get(
        PLATFORM_INVITES, params={"status": "EXPIRED"}, headers=platform
    )
    assert [item["id"] for item in expired_list.json()["items"]] == [expired]


async def test_platform_invites_list_paginates(
    client: AsyncClient, platform: dict[str, str]
) -> None:
    created = []
    for _ in range(3):
        solo = await make_solo_org(client)
        created.append(await propose(client, solo.headers, admin_body()))
    first = (await client.get(PLATFORM_INVITES, params={"limit": 2}, headers=platform)).json()
    assert len(first["items"]) == 2 and first["next_cursor"]
    second = (
        await client.get(
            PLATFORM_INVITES,
            params={"limit": 2, "cursor": first["next_cursor"]},
            headers=platform,
        )
    ).json()
    seen = [i["id"] for i in first["items"] + second["items"]]
    assert sorted(seen) == sorted(created)
    assert second["next_cursor"] is None


async def test_approved_invite_leaves_the_list(
    client: AsyncClient, solo: SoloOrg, platform: dict[str, str]
) -> None:
    invite_id = await propose(client, solo.headers, admin_body())
    await client.post(f"{PLATFORM_INVITES}/{invite_id}/approve", headers=platform)
    pending = (await client.get(PLATFORM_INVITES, headers=platform)).json()["items"]
    approved = (
        await client.get(PLATFORM_INVITES, params={"status": "APPROVED"}, headers=platform)
    ).json()["items"]
    assert pending == []
    assert [i["id"] for i in approved] == [invite_id]
