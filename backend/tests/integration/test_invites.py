"""BE-08: invites — propose, approve (two-person rule), revoke, accept, roster freeze, expiry."""

import asyncio
import logging
import uuid
from datetime import timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

from app.core.time import utcnow
from app.db.enums import InviteStatus, OrgType, UserRole
from app.db.models import Assignment, Election, Invite, LedgerEntry, Organization, User
from tests.db import create_app, get_sessionmaker
from tests.factories import (
    DEFAULT_PASSWORD,
    auth_header,
    login,
    make_assignment,
    make_election,
    make_org,
    make_user,
)

INVITES = "/api/v1/org/invites"
ACCEPT = "/api/v1/invites/accept"
INVITE_KEYS = {
    "id", "org_id", "election_id", "role", "invitee_name", "invitee_email", "invitee_phone",
    "pu_id", "status", "proposed_by", "approved_by", "approved_at", "is_post_freeze", "reason",
    "expires_at", "accepted_by", "accepted_at", "created_at",
}  # fmt: skip
PHONE = "+2348030000777"
PIN = "482913"
REASON = "Original officer is ill and cannot attend"


class Team:
    """An approved INEC org with two admins (A proposes, B approves)."""

    def __init__(self, org: Organization, a: User, b: User, ha: dict[str, str], hb: dict[str, str]):
        self.org, self.a, self.b, self.ha, self.hb = org, a, b, ha, hb


async def make_team(
    client: AsyncClient, org_type: OrgType = OrgType.INEC, label: str | None = None
) -> Team:
    org = await make_org(org_type, party_label=label)
    a = await make_user(org, UserRole.ORG_ADMIN)
    b = await make_user(org, UserRole.ORG_ADMIN)
    ha = auth_header(await login(client, a.email or "", DEFAULT_PASSWORD))
    hb = auth_header(await login(client, b.email or "", DEFAULT_PASSWORD))
    return Team(org, a, b, ha, hb)


@pytest.fixture
async def team(client: AsyncClient) -> Team:
    return await make_team(client)


@pytest.fixture
async def election() -> Election:
    return await make_election(phase="BEFORE_FREEZE")


def officer_body(election_id: uuid.UUID, pu_id: str = "SIM-00012", **extra: Any) -> dict[str, Any]:
    return {
        "role": "OFFICER",
        "election_id": str(election_id),
        "invitee_name": "Amina Bello",
        "invitee_email": None,
        "invitee_phone": PHONE,
        "pu_id": pu_id,
        "reason": None,
        **extra,
    }


def admin_body(email: str = "tunde@example.org") -> dict[str, Any]:
    return {
        "role": "ORG_ADMIN",
        "invitee_name": "Tunde Okafor",
        "invitee_email": email,
        "invitee_phone": None,
        "reason": None,
    }


def error(response: Any) -> dict[str, Any]:
    body: dict[str, Any] = response.json()["error"]
    return body


async def propose(client: AsyncClient, team: Team, body: dict[str, Any]) -> dict[str, Any]:
    response = await client.post(INVITES, json=body, headers=team.ha)
    assert response.status_code == 201, response.text
    result: dict[str, Any] = response.json()
    return result


async def approve(client: AsyncClient, team: Team, invite_id: str) -> dict[str, Any]:
    response = await client.post(f"{INVITES}/{invite_id}/approve", headers=team.hb)
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


async def ledger_entries() -> list[LedgerEntry]:
    async with get_sessionmaker()() as session:
        result = await session.execute(select(LedgerEntry).order_by(LedgerEntry.seq))
        return list(result.scalars())


async def set_invite(invite_id: str, **values: Any) -> None:
    async with get_sessionmaker()() as session, session.begin():
        await session.execute(
            update(Invite).where(Invite.id == uuid.UUID(invite_id)).values(**values)
        )


async def stored_status(invite_id: str) -> InviteStatus:
    async with get_sessionmaker()() as session:
        invite = await session.get(Invite, uuid.UUID(invite_id))
        assert invite is not None
        return invite.status


# ---- round trips -------------------------------------------------------------------------


async def test_full_invite_round_trip_officer(
    client: AsyncClient, team: Team, election: Election
) -> None:
    proposed = await propose(client, team, officer_body(election.id))
    assert set(proposed) == INVITE_KEYS
    assert proposed["status"] == "PROPOSED"
    assert proposed["proposed_by"] == team.a.pseudonym
    assert proposed["is_post_freeze"] is False
    assert "code_hash" not in proposed  # never exposed

    approved = await approve(client, team, proposed["id"])
    assert set(approved) == {"invite", "one_time_code"}
    code = approved["one_time_code"]
    assert approved["invite"]["status"] == "APPROVED"
    assert approved["invite"]["approved_by"] == team.b.pseudonym
    assert approved["invite"]["expires_at"] == proposed["expires_at"]  # not extended

    # Case-insensitive, spaces instead of dashes: still accepted.
    accepted = await client.post(
        ACCEPT, json={"code": code.lower().replace("-", " "), "secret": PIN}
    )
    assert accepted.status_code == 201, accepted.text
    body = accepted.json()
    assert {"access_token", "refresh_token", "user"} <= set(body)
    user = body["user"]
    assert user["role"] == "OFFICER"
    assert user["display_name"] == "Amina Bello"
    assert user["pseudonym"].startswith("OFF-")
    assert [a["pu_id"] for a in user["assignments"]] == ["SIM-00012"]

    tokens = await login(client, PHONE, PIN)
    me = (await client.get("/api/v1/me", headers=auth_header(tokens))).json()
    assert me["assignments"][0]["election_id"] == str(election.id)

    listed = (await client.get(INVITES, headers=team.ha)).json()["items"]
    assert listed[0]["status"] == "ACCEPTED"
    assert listed[0]["accepted_by"] == user["pseudonym"]

    events = [e for e in await ledger_entries() if e.event_type != "LOGIN"]
    assert [e.event_type for e in events] == [
        "INVITE_PROPOSED", "INVITE_APPROVED", "INVITE_ACCEPTED", "ASSIGNMENT_CREATED",
    ]  # fmt: skip
    assert [e.actor for e in events] == [
        team.a.pseudonym, team.b.pseudonym, user["pseudonym"], user["pseudonym"],
    ]  # fmt: skip
    compact = code.replace("-", "")
    for entry in events:
        text = str(entry.payload)
        for secret in (code, compact, "Amina", PHONE, PIN):
            assert secret not in text


async def test_invite_second_org_admin_round_trip(client: AsyncClient, team: Team) -> None:
    proposed = await propose(client, team, admin_body("Tunde@Example.ORG"))
    assert proposed["invitee_email"] == "tunde@example.org"
    assert proposed["election_id"] is None and proposed["pu_id"] is None
    code = (await approve(client, team, proposed["id"]))["one_time_code"]

    pin_like = await client.post(ACCEPT, json={"code": code, "secret": PIN})
    assert pin_like.status_code == 422
    assert error(pin_like)["details"][0]["field"] == "secret"

    accepted = await client.post(ACCEPT, json={"code": code, "secret": "tunde-password-1"})
    assert accepted.status_code == 201, accepted.text
    user = accepted.json()["user"]
    assert user["role"] == "ORG_ADMIN"
    assert user["pseudonym"].startswith("ADM-")
    assert user["assignments"] == []
    async with get_sessionmaker()() as session:
        assert (await session.execute(select(Assignment))).first() is None
    events = [e.event_type for e in await ledger_entries() if e.event_type != "LOGIN"]
    assert events == ["INVITE_PROPOSED", "INVITE_APPROVED", "INVITE_ACCEPTED"]


async def test_bad_pin_on_officer_accept_is_validation_failed(
    client: AsyncClient, team: Team, election: Election
) -> None:
    proposed = await propose(client, team, officer_body(election.id))
    code = (await approve(client, team, proposed["id"]))["one_time_code"]
    for bad in ("123456", "111111", "12345"):
        response = await client.post(ACCEPT, json={"code": code, "secret": bad})
        assert response.status_code == 422
    assert (await client.post(ACCEPT, json={"code": code, "secret": PIN})).status_code == 201


# ---- propose rules -------------------------------------------------------------------------


async def test_self_approval_returns_same_approver(
    client: AsyncClient, team: Team, election: Election
) -> None:
    proposed = await propose(client, team, officer_body(election.id))
    response = await client.post(f"{INVITES}/{proposed['id']}/approve", headers=team.ha)
    assert response.status_code == 409
    assert error(response)["code"] == "SAME_APPROVER"


async def test_propose_for_assigned_unit_returns_already_assigned(
    client: AsyncClient, team: Team, election: Election
) -> None:
    officer = await make_user(team.org, UserRole.OFFICER)
    await make_assignment(officer, "SIM-00012", election)
    response = await client.post(INVITES, json=officer_body(election.id), headers=team.ha)
    assert response.status_code == 409
    assert error(response)["code"] == "ALREADY_ASSIGNED"


async def test_second_open_invite_same_unit_conflict(
    client: AsyncClient, team: Team, election: Election
) -> None:
    await propose(client, team, officer_body(election.id))
    response = await client.post(
        INVITES, json=officer_body(election.id, invitee_phone="+2348030000888"), headers=team.ha
    )
    assert response.status_code == 409
    assert error(response)["code"] == "CONFLICT"


async def test_other_org_may_invite_for_the_same_unit(
    client: AsyncClient, team: Team, election: Election
) -> None:
    await propose(client, team, officer_body(election.id))
    other = await make_team(client, OrgType.PARTY, "A")
    response = await client.post(
        INVITES, json=officer_body(election.id, invitee_phone="+2348030000888"), headers=other.ha
    )
    assert response.status_code == 201


async def test_unknown_unit_422(client: AsyncClient, team: Team, election: Election) -> None:
    response = await client.post(
        INVITES, json=officer_body(election.id, "SIM-99999"), headers=team.ha
    )
    assert response.status_code == 422
    assert error(response)["details"] == [{"field": "pu_id", "issue": "unknown polling unit"}]


async def test_wrong_election_is_not_found(
    client: AsyncClient, team: Team, election: Election
) -> None:
    response = await client.post(INVITES, json=officer_body(uuid.uuid4()), headers=team.ha)
    assert response.status_code == 404


async def test_existing_user_email_conflict(client: AsyncClient, team: Team) -> None:
    response = await client.post(INVITES, json=admin_body(team.a.email or ""), headers=team.ha)
    assert response.status_code == 409
    assert error(response)["details"] == [
        {"field": "invitee_email", "issue": "already used by a user"}
    ]


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"invitee_email": None, "invitee_phone": None}, "invitee_email"),
        ({"invitee_phone": "08030000001"}, "invitee_phone"),
        ({"pu_id": None}, "pu_id"),
    ],
)
async def test_propose_validation(
    client: AsyncClient, team: Team, election: Election, body: dict[str, Any], field: str
) -> None:
    response = await client.post(INVITES, json=officer_body(election.id, **body), headers=team.ha)
    assert response.status_code == 422
    assert error(response)["details"][0]["field"] == field


async def test_admin_invite_with_unit_is_rejected(client: AsyncClient, team: Team) -> None:
    response = await client.post(
        INVITES, json={**admin_body(), "pu_id": "SIM-00012"}, headers=team.ha
    )
    assert response.status_code == 422
    assert error(response)["details"][0]["field"] == "pu_id"


# ---- roster freeze -------------------------------------------------------------------------


async def test_post_freeze_propose_without_reason_roster_frozen(
    client: AsyncClient, team: Team
) -> None:
    election = await make_election(phase="FROZEN")
    for reason in (None, "too short", "a b c d e f g h i"):
        response = await client.post(
            INVITES, json=officer_body(election.id, reason=reason), headers=team.ha
        )
        assert response.status_code == 409
        assert error(response)["code"] == "ROSTER_FROZEN"


async def test_post_freeze_admin_invite_ignores_freeze(client: AsyncClient, team: Team) -> None:
    await make_election(phase="FROZEN")
    proposed = await propose(client, team, admin_body())
    assert proposed["is_post_freeze"] is False


async def test_post_freeze_propose_with_reason_marks_post_freeze(
    client: AsyncClient, team: Team
) -> None:
    election = await make_election(phase="FROZEN")
    proposed = await propose(client, team, officer_body(election.id, reason=REASON))
    assert proposed["is_post_freeze"] is True
    assert proposed["reason"] == REASON
    (entry,) = [e for e in await ledger_entries() if e.event_type == "INVITE_PROPOSED"]
    assert entry.payload["is_post_freeze"] is True
    assert REASON not in str(entry.payload)


async def test_approve_after_freeze_without_reason_roster_frozen(
    client: AsyncClient, team: Team, election: Election
) -> None:
    proposed = await propose(client, team, officer_body(election.id))  # before the freeze
    async with get_sessionmaker()() as session, session.begin():
        now = utcnow()
        await session.execute(
            update(Election)
            .where(Election.id == election.id)
            .values(roster_freeze_at=now - timedelta(minutes=1))
        )
    response = await client.post(f"{INVITES}/{proposed['id']}/approve", headers=team.hb)
    assert response.status_code == 409
    assert error(response)["code"] == "ROSTER_FROZEN"


async def test_approve_after_freeze_with_reason_marks_post_freeze(
    client: AsyncClient, team: Team, election: Election
) -> None:
    proposed = await propose(client, team, officer_body(election.id, reason=REASON))
    assert proposed["is_post_freeze"] is False
    async with get_sessionmaker()() as session, session.begin():
        await session.execute(
            update(Election)
            .where(Election.id == election.id)
            .values(roster_freeze_at=utcnow() - timedelta(minutes=1))
        )
    approved = await approve(client, team, proposed["id"])
    assert approved["invite"]["is_post_freeze"] is True


async def test_accepted_post_freeze_assignment_is_marked(client: AsyncClient, team: Team) -> None:
    election = await make_election(phase="FROZEN")
    proposed = await propose(client, team, officer_body(election.id, reason=REASON))
    code = (await approve(client, team, proposed["id"]))["one_time_code"]
    accepted = await client.post(ACCEPT, json={"code": code, "secret": PIN})
    assert accepted.status_code == 201
    assert accepted.json()["user"]["assignments"][0]["is_post_freeze"] is True
    (entry,) = [e for e in await ledger_entries() if e.event_type == "ASSIGNMENT_CREATED"]
    assert entry.payload["is_post_freeze"] is True


# ---- expiry --------------------------------------------------------------------------------


async def test_expired_invite_listed_as_expired(
    client: AsyncClient, team: Team, election: Election
) -> None:
    proposed = await propose(client, team, officer_body(election.id))
    await set_invite(proposed["id"], expires_at=utcnow() - timedelta(seconds=1))
    items = (await client.get(INVITES, headers=team.ha)).json()["items"]
    assert items[0]["status"] == "EXPIRED"
    expired = (await client.get(INVITES, params={"status": "EXPIRED"}, headers=team.ha)).json()
    assert [i["id"] for i in expired["items"]] == [proposed["id"]]
    still_proposed = (
        await client.get(INVITES, params={"status": "PROPOSED"}, headers=team.ha)
    ).json()
    assert still_proposed["items"] == []
    assert await stored_status(proposed["id"]) == InviteStatus.PROPOSED  # reads never write


async def test_approve_expired_invite_not_approvable_and_persisted(
    client: AsyncClient, team: Team, election: Election
) -> None:
    proposed = await propose(client, team, officer_body(election.id))
    await set_invite(proposed["id"], expires_at=utcnow() - timedelta(seconds=1))
    response = await client.post(f"{INVITES}/{proposed['id']}/approve", headers=team.hb)
    assert response.status_code == 409
    assert error(response)["code"] == "INVITE_NOT_APPROVABLE"
    assert await stored_status(proposed["id"]) == InviteStatus.EXPIRED
    assert [e.event_type for e in await ledger_entries() if e.event_type != "LOGIN"] == [
        "INVITE_PROPOSED"
    ]  # no ledger entry for expiry


async def test_expired_open_invite_does_not_block_new_proposal(
    client: AsyncClient, team: Team, election: Election
) -> None:
    proposed = await propose(client, team, officer_body(election.id))
    await set_invite(proposed["id"], expires_at=utcnow() - timedelta(seconds=1))
    assert (
        await client.post(INVITES, json=officer_body(election.id), headers=team.ha)
    ).status_code == 201


async def test_accept_expired_code_invalid(
    client: AsyncClient, team: Team, election: Election
) -> None:
    proposed = await propose(client, team, officer_body(election.id))
    code = (await approve(client, team, proposed["id"]))["one_time_code"]
    await set_invite(proposed["id"], expires_at=utcnow() - timedelta(seconds=1))
    response = await client.post(ACCEPT, json={"code": code, "secret": PIN})
    assert response.status_code == 400
    assert error(response)["code"] == "INVITE_CODE_INVALID"
    assert await stored_status(proposed["id"]) == InviteStatus.EXPIRED


# ---- codes ---------------------------------------------------------------------------------


async def test_code_reuse_after_accept_invalid(
    client: AsyncClient, team: Team, election: Election
) -> None:
    proposed = await propose(client, team, officer_body(election.id))
    code = (await approve(client, team, proposed["id"]))["one_time_code"]
    assert (await client.post(ACCEPT, json={"code": code, "secret": PIN})).status_code == 201
    again = await client.post(ACCEPT, json={"code": code, "secret": "593017"})
    assert again.status_code == 400
    assert error(again)["code"] == "INVITE_CODE_INVALID"


async def test_revoked_code_invalid(client: AsyncClient, team: Team, election: Election) -> None:
    proposed = await propose(client, team, officer_body(election.id))
    code = (await approve(client, team, proposed["id"]))["one_time_code"]
    revoked = await client.post(
        f"{INVITES}/{proposed['id']}/revoke", json={"reason": "Wrong person"}, headers=team.ha
    )
    assert revoked.status_code == 200
    assert revoked.json()["status"] == "REVOKED"
    response = await client.post(ACCEPT, json={"code": code, "secret": PIN})
    assert error(response)["code"] == "INVITE_CODE_INVALID"
    (entry,) = [e for e in await ledger_entries() if e.event_type == "INVITE_REVOKED"]
    assert entry.payload == {"invite_id": proposed["id"], "reason": "Wrong person"}


async def test_revoke_without_body_and_twice(
    client: AsyncClient, team: Team, election: Election
) -> None:
    proposed = await propose(client, team, officer_body(election.id))
    assert (
        await client.post(f"{INVITES}/{proposed['id']}/revoke", headers=team.ha)
    ).status_code == 200
    again = await client.post(f"{INVITES}/{proposed['id']}/revoke", headers=team.ha)
    assert again.status_code == 409
    assert error(again)["code"] == "CONFLICT"


async def test_wrong_code_invalid(client: AsyncClient) -> None:
    for code in ("TT-0000-0000-0000", "not-a-code", "TT-AAAA-BBBB"):
        response = await client.post(ACCEPT, json={"code": code, "secret": PIN})
        assert response.status_code == 400
        assert error(response)["code"] == "INVITE_CODE_INVALID"


@pytest.mark.committing
async def test_concurrent_accepts_same_code_only_one_succeeds(client: AsyncClient) -> None:
    team = await make_team(client)
    election = await make_election(phase="BEFORE_FREEZE")
    proposed = await propose(client, team, officer_body(election.id))
    code = (await approve(client, team, proposed["id"]))["one_time_code"]
    responses = await asyncio.gather(
        *(client.post(ACCEPT, json={"code": code, "secret": PIN}) for _ in range(2))
    )
    assert sorted(r.status_code for r in responses) == [201, 400]
    async with get_sessionmaker()() as session:
        assert len((await session.execute(select(Assignment))).all()) == 1


async def test_accept_rate_limited_after_10_per_hour(client: AsyncClient) -> None:
    for _ in range(10):
        response = await client.post(ACCEPT, json={"code": "TT-0000-0000-0000", "secret": PIN})
        assert response.status_code == 400
    eleventh = await client.post(ACCEPT, json={"code": "TT-0000-0000-0000", "secret": PIN})
    assert eleventh.status_code == 429
    assert "retry-after" in eleventh.headers


async def test_accept_rate_limit_is_per_ip(client: AsyncClient) -> None:
    for _ in range(10):
        await client.post(ACCEPT, json={})
    other_ip = AsyncClient(
        transport=ASGITransport(app=create_app(), client=("10.9.9.9", 5000)), base_url="http://test"
    )
    async with other_ip as c:
        response = await c.post(ACCEPT, json={"code": "TT-0000-0000-0000", "secret": PIN})
    assert response.status_code == 400


# ---- scoping and secrecy -------------------------------------------------------------------


async def test_other_org_cannot_see_or_approve_invite(
    client: AsyncClient, team: Team, election: Election
) -> None:
    proposed = await propose(client, team, officer_body(election.id))
    other = await make_team(client, OrgType.OBSERVER)
    assert (await client.get(INVITES, headers=other.ha)).json()["items"] == []
    for action in ("approve", "revoke"):
        response = await client.post(f"{INVITES}/{proposed['id']}/{action}", headers=other.hb)
        assert response.status_code == 404
        assert error(response)["code"] == "NOT_FOUND"


async def test_list_filters_and_paginates_newest_first(
    client: AsyncClient, team: Team, election: Election
) -> None:
    ids = []
    for i, pu in enumerate(("SIM-00001", "SIM-00002", "SIM-00003")):
        body = officer_body(election.id, pu, invitee_phone=f"+23480300009{i:02d}")
        ids.append((await propose(client, team, body))["id"])
    first = (await client.get(INVITES, params={"limit": 2}, headers=team.ha)).json()
    second = (
        await client.get(
            INVITES, params={"limit": 2, "cursor": first["next_cursor"]}, headers=team.ha
        )
    ).json()
    assert len(first["items"]) == 2 and second["next_cursor"] is None
    assert {i["id"] for i in first["items"] + second["items"]} == set(ids)
    by_unit = (await client.get(INVITES, params={"pu_id": "SIM-00002"}, headers=team.ha)).json()
    assert [i["pu_id"] for i in by_unit["items"]] == ["SIM-00002"]


async def test_code_never_in_logs(
    client: AsyncClient, team: Team, election: Election, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    proposed = await propose(client, team, officer_body(election.id))
    code = (await approve(client, team, proposed["id"]))["one_time_code"]
    accepted = await client.post(ACCEPT, json={"code": code, "secret": PIN})
    assert accepted.status_code == 201
    logged = caplog.text + " ".join(str(r.__dict__) for r in caplog.records)
    assert caplog.records, "expected access log records to be captured"
    for secret in (code, code.replace("-", ""), PIN):
        assert secret not in logged
