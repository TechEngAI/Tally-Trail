"""BE-09: devices (register, revoke) and assignments (list, revoke)."""

import base64
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from httpx import AsyncClient
from sqlalchemy import select, update

from app.core.device_keys import jwk_thumbprint
from app.core.errors import AppError
from app.db.enums import OrgType, UserRole
from app.db.models import Assignment, Device, LedgerEntry, Organization, User
from app.services.auth import Principal
from app.services.scope import require_assignment
from tests.db import get_sessionmaker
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

DEVICES = "/api/v1/devices"
ASSIGNMENTS = "/api/v1/org/assignments"
ASSIGNMENT_KEYS = {"id", "pu_id", "unit", "user", "is_post_freeze", "assigned_at", "revoked_at"}
UNIT_KEYS = {
    "pu_id", "zone", "state", "lga", "ward", "settlement", "registered_voters", "network_coverage",
}  # fmt: skip
REASON = "Officer moved to another ward"


def new_jwk() -> dict[str, str]:
    numbers = ec.generate_private_key(ec.SECP256R1()).public_key().public_numbers()

    def b64u(value: int) -> str:
        return base64.urlsafe_b64encode(value.to_bytes(32, "big")).rstrip(b"=").decode()

    return {"kty": "EC", "crv": "P-256", "x": b64u(numbers.x), "y": b64u(numbers.y)}


def error(response: Any) -> dict[str, Any]:
    body: dict[str, Any] = response.json()["error"]
    return body


async def officer_headers(client: AsyncClient, user: User) -> dict[str, str]:
    return auth_header(await login(client, user.phone or "", DEFAULT_PIN))


async def admin_headers(client: AsyncClient, user: User) -> dict[str, str]:
    return auth_header(await login(client, user.email or "", DEFAULT_PASSWORD))


async def ledger(event_type: str) -> list[LedgerEntry]:
    async with get_sessionmaker()() as session:
        result = await session.execute(
            select(LedgerEntry)
            .where(LedgerEntry.event_type == event_type)
            .order_by(LedgerEntry.seq)
        )
        return list(result.scalars())


@pytest.fixture
async def org() -> Organization:
    return await make_org(OrgType.PARTY, party_label="A")


@pytest.fixture
async def officer(org: Organization) -> User:
    return await make_user(org, UserRole.OFFICER)


@pytest.fixture
async def admin(org: Organization) -> User:
    return await make_user(org, UserRole.ORG_ADMIN)


# ---- devices -------------------------------------------------------------------------------


async def test_register_device_then_me_shows_active_device(
    client: AsyncClient, officer: User
) -> None:
    headers = await officer_headers(client, officer)
    jwk = new_jwk()
    response = await client.post(
        DEVICES, json={"public_key_jwk": {**jwk, "kid": "phone"}}, headers=headers
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == {"id", "key_fingerprint", "registered_at"}
    assert body["key_fingerprint"] == jwk_thumbprint(jwk)

    me = (await client.get("/api/v1/me", headers=headers)).json()
    assert me["active_device"] == body

    (entry,) = await ledger("DEVICE_REGISTERED")
    assert entry.actor == officer.pseudonym
    assert entry.payload == {"device_id": body["id"], "key_fingerprint": body["key_fingerprint"]}
    async with get_sessionmaker()() as session:
        stored = await session.get(Device, body["id"])
    assert stored is not None and stored.public_key_jwk == jwk  # only the required members


@pytest.mark.parametrize(
    ("jwk", "issue"),
    [
        ({"kty": "EC", "crv": "P-384", "x": "a", "y": "b"}, "crv must be P-256"),
        ({"d": "secret-part"}, "private key member 'd' must not be sent"),
    ],
)
async def test_invalid_key_is_validation_failed(
    client: AsyncClient, officer: User, jwk: dict[str, str], issue: str
) -> None:
    body = {"public_key_jwk": {**new_jwk(), **jwk}}
    response = await client.post(DEVICES, json=body, headers=await officer_headers(client, officer))
    assert response.status_code == 422
    assert error(response)["details"] == [{"field": "public_key_jwk", "issue": issue}]


async def test_second_device_returns_device_limit(client: AsyncClient, officer: User) -> None:
    headers = await officer_headers(client, officer)
    assert (
        await client.post(DEVICES, json={"public_key_jwk": new_jwk()}, headers=headers)
    ).status_code == 201
    second = await client.post(DEVICES, json={"public_key_jwk": new_jwk()}, headers=headers)
    assert second.status_code == 409
    assert error(second)["code"] == "DEVICE_LIMIT"


async def test_duplicate_thumbprint_conflict(client: AsyncClient, org: Organization) -> None:
    jwk = new_jwk()
    first = await make_user(org, UserRole.OFFICER)
    second = await make_user(org, UserRole.OFFICER)
    ok = await client.post(
        DEVICES, json={"public_key_jwk": jwk}, headers=await officer_headers(client, first)
    )
    assert ok.status_code == 201
    dup = await client.post(
        DEVICES, json={"public_key_jwk": jwk}, headers=await officer_headers(client, second)
    )
    assert dup.status_code == 409
    assert error(dup)["code"] == "CONFLICT"


async def test_new_device_allowed_after_revoking_the_old_one(
    client: AsyncClient, officer: User
) -> None:
    headers = await officer_headers(client, officer)
    first = (await client.post(DEVICES, json={"public_key_jwk": new_jwk()}, headers=headers)).json()
    assert (await client.delete(f"{DEVICES}/{first['id']}", headers=headers)).status_code == 204
    again = await client.post(DEVICES, json={"public_key_jwk": new_jwk()}, headers=headers)
    assert again.status_code == 201


async def test_officer_can_revoke_own_device_not_others(
    client: AsyncClient, org: Organization, officer: User
) -> None:
    headers = await officer_headers(client, officer)
    mine = await make_device(officer)
    colleague = await make_user(org, UserRole.OFFICER)
    theirs = await make_device(colleague)

    other = await client.delete(f"{DEVICES}/{theirs.id}", headers=headers)
    assert other.status_code == 404
    assert error(other)["code"] == "NOT_FOUND"
    response = await client.delete(f"{DEVICES}/{mine.id}", headers=headers)
    assert response.status_code == 204
    assert response.content == b""
    (entry,) = await ledger("DEVICE_REVOKED")
    assert entry.payload == {"device_id": str(mine.id), "by": officer.pseudonym}
    me = (await client.get("/api/v1/me", headers=headers)).json()
    assert me["active_device"] is None


async def test_admin_can_revoke_device_in_own_org_not_other_org(
    client: AsyncClient, officer: User, admin: User
) -> None:
    headers = await admin_headers(client, admin)
    device = await make_device(officer)
    other_org = await make_org(OrgType.OBSERVER)
    foreign = await make_device(await make_user(other_org, UserRole.OFFICER))

    assert (await client.delete(f"{DEVICES}/{foreign.id}", headers=headers)).status_code == 404
    assert (await client.delete(f"{DEVICES}/{device.id}", headers=headers)).status_code == 204
    (entry,) = await ledger("DEVICE_REVOKED")
    assert entry.actor == admin.pseudonym
    assert entry.payload["by"] == admin.pseudonym


async def test_revoke_already_revoked_is_204_without_ledger(
    client: AsyncClient, officer: User
) -> None:
    headers = await officer_headers(client, officer)
    device = await make_device(officer)
    for _ in range(2):
        assert (await client.delete(f"{DEVICES}/{device.id}", headers=headers)).status_code == 204
    assert len(await ledger("DEVICE_REVOKED")) == 1


async def test_unknown_device_is_not_found(client: AsyncClient, admin: User) -> None:
    response = await client.delete(
        f"{DEVICES}/00000000-0000-4000-8000-000000000000",
        headers=await admin_headers(client, admin),
    )
    assert response.status_code == 404


# ---- assignments -------------------------------------------------------------------------


async def test_list_assignments_filters_and_paginates(
    client: AsyncClient, org: Organization, admin: User
) -> None:
    election = await make_election()
    officers = [
        await make_user(org, UserRole.OFFICER, display_name=f"Officer {i}") for i in range(4)
    ]
    units = ["SIM-00001", "SIM-00002", "SIM-00003", "SIM-00004"]
    created = [await make_assignment(o, u, election) for o, u in zip(officers, units, strict=True)]
    async with get_sessionmaker()() as session, session.begin():
        await session.execute(
            update(Assignment)
            .where(Assignment.id == created[3].id)
            .values(revoked_at=created[3].assigned_at)
        )
    headers = await admin_headers(client, admin)

    first = (await client.get(ASSIGNMENTS, params={"limit": 2}, headers=headers)).json()
    second = (
        await client.get(
            ASSIGNMENTS, params={"limit": 2, "cursor": first["next_cursor"]}, headers=headers
        )
    ).json()
    assert len(first["items"]) == 2 and len(second["items"]) == 1
    assert second["next_cursor"] is None
    active_ids = {i["id"] for i in first["items"] + second["items"]}
    assert active_ids == {str(a.id) for a in created[:3]}

    item = first["items"][0]
    assert set(item) == ASSIGNMENT_KEYS
    assert set(item["unit"]) == UNIT_KEYS
    assert set(item["user"]) == {"pseudonym", "display_name", "phone", "email"}
    assert item["user"]["display_name"].startswith("Officer ")
    assert item["revoked_at"] is None

    revoked = (await client.get(ASSIGNMENTS, params={"active": "false"}, headers=headers)).json()
    assert [i["id"] for i in revoked["items"]] == [str(created[3].id)]
    assert revoked["items"][0]["revoked_at"] is not None
    by_unit = (await client.get(ASSIGNMENTS, params={"pu_id": "SIM-00002"}, headers=headers)).json()
    assert [i["pu_id"] for i in by_unit["items"]] == ["SIM-00002"]


async def test_assignments_list_hides_other_orgs(
    client: AsyncClient, officer: User, admin: User
) -> None:
    election = await make_election()
    await make_assignment(officer, "SIM-00012", election)
    other_org = await make_org(OrgType.OBSERVER)
    other_admin = await make_user(other_org, UserRole.ORG_ADMIN)
    response = await client.get(ASSIGNMENTS, headers=await admin_headers(client, other_admin))
    assert response.json() == {"items": [], "next_cursor": None}


async def test_revoke_assignment_revokes_device_and_refresh_tokens(
    client: AsyncClient, org: Organization, officer: User, admin: User
) -> None:
    election = await make_election()
    assignment = await make_assignment(officer, "SIM-00012", election)
    officer_tokens = await login(client, officer.phone or "", DEFAULT_PIN)
    device = await make_device(officer)
    headers = await admin_headers(client, admin)

    response = await client.post(
        f"{ASSIGNMENTS}/{assignment.id}/revoke", json={"reason": REASON}, headers=headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == ASSIGNMENT_KEYS
    assert body["revoked_at"] is not None

    async with get_sessionmaker()() as session:
        stored_device = await session.get(Device, device.id)
        stored_user = await session.get(User, officer.id)
    assert stored_device is not None and stored_device.revoked_at is not None
    assert stored_user is not None and stored_user.is_active  # the account stays active

    refresh = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": officer_tokens["refresh_token"]}
    )
    assert refresh.status_code == 401

    (revoked,) = await ledger("ASSIGNMENT_REVOKED")
    assert revoked.actor == admin.pseudonym
    assert revoked.payload == {
        "assignment_id": str(assignment.id),
        "pu_id": "SIM-00012",
        "reason": REASON,
    }
    (device_entry,) = await ledger("DEVICE_REVOKED")
    assert device_entry.payload == {"device_id": str(device.id), "by": admin.pseudonym}
    assert device_entry.seq < revoked.seq


async def test_revoke_assignment_twice_conflict_and_short_reason(
    client: AsyncClient, officer: User, admin: User
) -> None:
    election = await make_election()
    assignment = await make_assignment(officer, "SIM-00012", election)
    headers = await admin_headers(client, admin)
    url = f"{ASSIGNMENTS}/{assignment.id}/revoke"

    short = await client.post(url, json={"reason": "too short"}, headers=headers)
    assert short.status_code == 422
    assert error(short)["details"][0]["field"] == "reason"
    long = await client.post(url, json={"reason": "x" * 501}, headers=headers)
    assert long.status_code == 422

    assert (await client.post(url, json={"reason": REASON}, headers=headers)).status_code == 200
    again = await client.post(url, json={"reason": REASON}, headers=headers)
    assert again.status_code == 409
    assert error(again)["code"] == "CONFLICT"


async def test_revoke_other_orgs_assignment_is_not_found(
    client: AsyncClient, officer: User
) -> None:
    election = await make_election()
    assignment = await make_assignment(officer, "SIM-00012", election)
    other_admin = await make_user(await make_org(OrgType.OBSERVER), UserRole.ORG_ADMIN)
    response = await client.post(
        f"{ASSIGNMENTS}/{assignment.id}/revoke",
        json={"reason": REASON},
        headers=await admin_headers(client, other_admin),
    )
    assert response.status_code == 404


async def test_after_revoke_require_assignment_is_not_assigned(
    client: AsyncClient, org: Organization, officer: User, admin: User
) -> None:
    election = await make_election()
    assignment = await make_assignment(officer, "SIM-00012", election)
    principal = Principal(officer.id, org.id, org.type, org.status, officer.role, officer.pseudonym)
    async with get_sessionmaker()() as session:
        assert (
            await require_assignment(session, principal, "SIM-00012", election.id)
        ).id == assignment.id

    await client.post(
        f"{ASSIGNMENTS}/{assignment.id}/revoke",
        json={"reason": REASON},
        headers=await admin_headers(client, admin),
    )
    async with get_sessionmaker()() as session:
        with pytest.raises(AppError) as excinfo:
            await require_assignment(session, principal, "SIM-00012", election.id)
    assert excinfo.value.code == "NOT_ASSIGNED"
