"""BE-06: organisation requests, platform approval and suspension, platform-admin bootstrap."""

import asyncio
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.api.access import OrgAdminDep
from app.cli import run_create_platform_admin
from app.db.enums import OrgStatus, OrgType, UserRole
from app.db.models import LedgerEntry, Organization, User
from app.repositories import orgs as orgs_repo
from tests.db import create_app, get_sessionmaker
from tests.factories import (
    DEFAULT_PASSWORD,
    auth_header,
    login,
    make_org,
    make_platform_admin,
    make_user,
)

REQUESTS = "/api/v1/orgs/requests"
ORGS = "/api/v1/platform/orgs"
ORG_KEYS = {"id", "name", "type", "status", "party_label", "created_at", "approved_at"}
ADMIN_PASSWORD = "at-least-12-chars"  # noqa: S105 (test value)


def request_body(
    name: str = "Observer Group Lagos",
    org_type: str = "OBSERVER",
    party_label: str | None = None,
    email: str = "funke@example.org",
) -> dict[str, Any]:
    return {
        "name": name,
        "type": org_type,
        "party_label": party_label,
        "admin": {"display_name": "Funke Adeyemi", "email": email, "password": ADMIN_PASSWORD},
    }


async def platform_headers(client: AsyncClient) -> dict[str, str]:
    admin = await make_platform_admin()
    return auth_header(await login(client, admin.email or "", DEFAULT_PASSWORD))


def error(response: Any) -> dict[str, Any]:
    body: dict[str, Any] = response.json()["error"]
    return body


# ---- POST /orgs/requests ---------------------------------------------------------------


async def test_org_request_creates_pending_org_and_admin(client: AsyncClient) -> None:
    response = await client.post(REQUESTS, json=request_body(email="  Funke@Example.ORG "))
    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == {"org", "admin"}
    assert set(body["org"]) == ORG_KEYS
    assert set(body["admin"]) == {"pseudonym"}
    org = body["org"]
    assert (org["name"], org["type"], org["status"], org["party_label"]) == (
        "Observer Group Lagos",
        "OBSERVER",
        "PENDING",
        None,
    )
    assert org["approved_at"] is None
    pseudonym = body["admin"]["pseudonym"]
    assert pseudonym.startswith("ADM-") and len(pseudonym) == 10

    # The admin can log in (email stored lowercase) and sees the pending org.
    tokens = await login(client, "funke@example.org", ADMIN_PASSWORD)
    assert tokens["user"]["role"] == "ORG_ADMIN"
    assert tokens["user"]["org"]["status"] == "PENDING"

    async with get_sessionmaker()() as session:
        entry = (
            await session.execute(
                select(LedgerEntry).where(LedgerEntry.event_type == "ORG_REQUESTED")
            )
        ).scalar_one()
    assert entry.actor == pseudonym
    assert entry.payload == {
        "org_id": org["id"],
        "name": "Observer Group Lagos",
        "type": "OBSERVER",
        "party_label": None,
        "admin": pseudonym,
    }
    payload_text = str(entry.payload).lower()
    assert "funke@example.org" not in payload_text
    assert "funke adeyemi" not in payload_text


async def test_party_request_requires_label(client: AsyncClient) -> None:
    response = await client.post(REQUESTS, json=request_body("Party C Demo", "PARTY", None))
    assert response.status_code == 422
    assert error(response)["code"] == "VALIDATION_FAILED"
    assert error(response)["details"][0]["field"] == "party_label"


async def test_non_party_label_must_be_null(client: AsyncClient) -> None:
    response = await client.post(REQUESTS, json=request_body("INEC Demo", "INEC", "A"))
    assert response.status_code == 422
    assert error(response)["details"][0]["field"] == "party_label"


async def test_invalid_label_and_short_password_are_rejected(client: AsyncClient) -> None:
    bad_label = await client.post(REQUESTS, json=request_body("Party F", "PARTY", "F"))
    assert bad_label.status_code == 422
    body = request_body()
    body["admin"]["password"] = "short"  # noqa: S105 (test value)
    short = await client.post(REQUESTS, json=body)
    assert short.status_code == 422
    assert error(short)["details"][0]["field"] == "admin.password"


async def test_duplicate_party_label_conflict(client: AsyncClient) -> None:
    first = await client.post(REQUESTS, json=request_body("Party A Demo", "PARTY", "A"))
    assert first.status_code == 201
    second = await client.post(
        REQUESTS, json=request_body("Another Party", "PARTY", "A", email="other@example.org")
    )
    assert second.status_code == 409
    assert error(second)["code"] == "CONFLICT"
    assert [d["field"] for d in error(second)["details"]] == ["party_label"]


async def test_duplicate_org_name_conflict_case_insensitive(client: AsyncClient) -> None:
    assert (
        await client.post(REQUESTS, json=request_body("Observer Group Lagos"))
    ).status_code == 201
    response = await client.post(
        REQUESTS, json=request_body("OBSERVER group LAGOS", email="second@example.org")
    )
    assert response.status_code == 409
    assert [d["field"] for d in error(response)["details"]] == ["name"]


async def test_duplicate_email_conflict(client: AsyncClient) -> None:
    org = await make_org(OrgType.INEC)
    await make_user(org, email="taken@example.org")
    response = await client.post(REQUESTS, json=request_body(email="Taken@Example.org"))
    assert response.status_code == 409
    assert [d["field"] for d in error(response)["details"]] == ["admin.email"]


async def test_org_request_rate_limited_after_10_per_hour(client: AsyncClient) -> None:
    # Every attempt counts, even invalid ones.
    for i in range(10):
        body = request_body(f"Observer Group {i}", email=f"admin{i}@example.org")
        expected = 201 if i % 2 == 0 else 422
        if expected == 422:
            body["type"] = "NOT_A_TYPE"
        assert (await client.post(REQUESTS, json=body)).status_code == expected
    eleventh = await client.post(
        REQUESTS, json=request_body("Late Group", email="late@example.org")
    )
    assert eleventh.status_code == 429
    assert error(eleventh)["code"] == "RATE_LIMITED"
    assert int(eleventh.headers["retry-after"]) >= 1


# ---- pending admins (test-only write route) ----------------------------------------------


def app_with_write_route() -> FastAPI:
    app = create_app()

    @app.post("/api/v1/_test/org-write")
    async def org_write(principal: OrgAdminDep) -> dict[str, str]:
        return {"ok": principal.pseudonym}

    return app


async def _requested_admin(client: AsyncClient) -> tuple[str, dict[str, str]]:
    created = await client.post(REQUESTS, json=request_body())
    tokens = await login(client, "funke@example.org", ADMIN_PASSWORD)
    return created.json()["org"]["id"], auth_header(tokens)


async def test_pending_admin_cannot_write_until_approved(client: AsyncClient) -> None:
    _, admin = await _requested_admin(client)
    async with AsyncClient(
        transport=ASGITransport(app=app_with_write_route()), base_url="http://test"
    ) as c:
        response = await c.post("/api/v1/_test/org-write", headers=admin)
    assert response.status_code == 403
    assert error(response)["code"] == "ORG_PENDING"


async def test_pending_admin_can_write_after_approval(client: AsyncClient) -> None:
    org_id, admin = await _requested_admin(client)
    approved = await client.post(f"{ORGS}/{org_id}/approve", headers=await platform_headers(client))
    assert approved.status_code == 200
    async with AsyncClient(
        transport=ASGITransport(app=app_with_write_route()), base_url="http://test"
    ) as c:
        response = await c.post("/api/v1/_test/org-write", headers=admin)
    assert response.status_code == 200


# ---- approve ---------------------------------------------------------------------------


async def test_approve_sets_status_and_writes_ledger(client: AsyncClient) -> None:
    org = await make_org(OrgType.OBSERVER, status=OrgStatus.PENDING)
    platform = await platform_headers(client)
    response = await client.post(f"{ORGS}/{org.id}/approve", headers=platform)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == ORG_KEYS
    assert body["status"] == "APPROVED"
    assert body["approved_at"].endswith("Z")
    async with get_sessionmaker()() as session:
        entry = (
            await session.execute(
                select(LedgerEntry).where(LedgerEntry.event_type == "ORG_APPROVED")
            )
        ).scalar_one()
        stored = await session.get(Organization, org.id)
    assert entry.payload == {"org_id": str(org.id)}
    assert stored is not None and stored.approved_by is not None


async def test_approve_twice_second_gets_conflict(client: AsyncClient) -> None:
    org = await make_org(OrgType.OBSERVER, status=OrgStatus.PENDING)
    platform = await platform_headers(client)
    assert (await client.post(f"{ORGS}/{org.id}/approve", headers=platform)).status_code == 200
    second = await client.post(f"{ORGS}/{org.id}/approve", headers=platform)
    assert second.status_code == 409
    assert error(second)["code"] == "CONFLICT"


async def test_approve_unknown_or_platform_org_is_not_found(client: AsyncClient) -> None:
    platform_admin = await make_platform_admin()
    headers = auth_header(await login(client, platform_admin.email or "", DEFAULT_PASSWORD))
    unknown = await client.post(
        f"{ORGS}/00000000-0000-4000-8000-000000000000/approve", headers=headers
    )
    assert unknown.status_code == 404
    own = await client.post(f"{ORGS}/{platform_admin.org_id}/approve", headers=headers)
    assert own.status_code == 404


@pytest.mark.committing
async def test_concurrent_approvals_only_one_succeeds(client: AsyncClient) -> None:
    org = await make_org(OrgType.OBSERVER, status=OrgStatus.PENDING)
    platform = await platform_headers(client)
    responses = await asyncio.gather(
        *(client.post(f"{ORGS}/{org.id}/approve", headers=platform) for _ in range(2))
    )
    assert sorted(r.status_code for r in responses) == [200, 409]
    async with get_sessionmaker()() as session:
        count = await session.scalar(
            select(func.count())
            .select_from(LedgerEntry)
            .where(LedgerEntry.event_type == "ORG_APPROVED")
        )
    assert count == 1


# ---- suspend ---------------------------------------------------------------------------


async def test_suspend_revokes_refresh_tokens_and_blocks_access(client: AsyncClient) -> None:
    org = await make_org(OrgType.PARTY, party_label="D")
    member = await make_user(org, UserRole.ORG_ADMIN, email="member@example.org")
    tokens = await login(client, "member@example.org", DEFAULT_PASSWORD)
    platform = await platform_headers(client)

    response = await client.post(
        f"{ORGS}/{org.id}/suspend", json={"reason": "Repeated fake uploads"}, headers=platform
    )
    assert response.status_code == 200
    assert response.json()["status"] == "SUSPENDED"

    me = await client.get("/api/v1/me", headers=auth_header(tokens))
    assert me.status_code == 403
    assert error(me)["code"] == "ACCOUNT_DISABLED"
    refresh = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert refresh.status_code == 401
    assert error(refresh)["code"] == "REFRESH_INVALID"

    async with get_sessionmaker()() as session:
        entry = (
            await session.execute(
                select(LedgerEntry).where(LedgerEntry.event_type == "ORG_SUSPENDED")
            )
        ).scalar_one()
    assert entry.payload == {"org_id": str(org.id), "reason": "Repeated fake uploads"}
    assert member.pseudonym not in str(entry.payload)


async def test_suspend_pending_allowed_and_suspended_conflicts(client: AsyncClient) -> None:
    org = await make_org(OrgType.OBSERVER, status=OrgStatus.PENDING)
    platform = await platform_headers(client)
    body = {"reason": "Not a real observer group"}
    assert (
        await client.post(f"{ORGS}/{org.id}/suspend", json=body, headers=platform)
    ).status_code == 200
    again = await client.post(f"{ORGS}/{org.id}/suspend", json=body, headers=platform)
    assert again.status_code == 409
    approve = await client.post(f"{ORGS}/{org.id}/approve", headers=platform)
    assert approve.status_code == 409


async def test_suspend_reason_needs_ten_non_space_characters(client: AsyncClient) -> None:
    org = await make_org(OrgType.OBSERVER)
    platform = await platform_headers(client)
    response = await client.post(
        f"{ORGS}/{org.id}/suspend", json={"reason": "a b c d e f g h i"}, headers=platform
    )
    assert response.status_code == 422
    assert error(response)["details"][0]["field"] == "reason"


async def test_suspend_reason_longer_than_500_characters_is_rejected(client: AsyncClient) -> None:
    org = await make_org(OrgType.OBSERVER)
    platform = await platform_headers(client)
    too_long = await client.post(
        f"{ORGS}/{org.id}/suspend", json={"reason": "x" * 501}, headers=platform
    )
    assert too_long.status_code == 422
    assert error(too_long)["details"][0]["field"] == "reason"
    at_limit = await client.post(
        f"{ORGS}/{org.id}/suspend", json={"reason": "x" * 500}, headers=platform
    )
    assert at_limit.status_code == 200


# ---- GET /platform/orgs ----------------------------------------------------------------


async def test_list_orgs_paginates_and_filters_by_status(client: AsyncClient) -> None:
    platform = await platform_headers(client)
    pending = [await make_org(OrgType.OBSERVER, status=OrgStatus.PENDING) for _ in range(3)]
    approved = [await make_org(OrgType.INEC, status=OrgStatus.APPROVED) for _ in range(2)]
    all_ids = {str(o.id) for o in pending + approved}

    seen: list[str] = []
    cursor = None
    pages = 0
    while True:
        params: dict[str, Any] = {"limit": 2}
        if cursor:
            params["cursor"] = cursor
        response = await client.get(ORGS, params=params, headers=platform)
        assert response.status_code == 200, response.text
        body = response.json()
        assert set(body) == {"items", "next_cursor"}
        pages += 1
        seen += [item["id"] for item in body["items"]]
        assert all(set(item) == ORG_KEYS for item in body["items"])
        cursor = body["next_cursor"]
        if cursor is None:
            break
    assert pages == 3
    assert len(seen) == len(set(seen)) == 5
    assert set(seen) == all_ids  # the PLATFORM org is excluded

    filtered = await client.get(ORGS, params={"status": "PENDING"}, headers=platform)
    assert {item["id"] for item in filtered.json()["items"]} == {str(o.id) for o in pending}
    assert filtered.json()["next_cursor"] is None


async def test_list_orgs_invalid_cursor_and_limit(client: AsyncClient) -> None:
    platform = await platform_headers(client)
    bad = await client.get(ORGS, params={"cursor": "not-a-cursor"}, headers=platform)
    assert bad.status_code == 422
    assert error(bad)["details"] == [{"field": "cursor", "issue": "invalid cursor"}]
    for limit in (0, 201):
        response = await client.get(ORGS, params={"limit": limit}, headers=platform)
        assert response.status_code == 422


# ---- create-platform-admin command -------------------------------------------------------


@pytest.mark.committing
async def test_create_platform_admin_command(capsys: pytest.CaptureFixture[str]) -> None:
    def password(_prompt: str) -> str:
        return "platform-password-123"

    first = await run_create_platform_admin(
        "Ops@Example.org", "Platform Operator", password, get_sessionmaker()
    )
    assert first == 0
    assert "Created platform admin ADM-" in capsys.readouterr().out

    second = await run_create_platform_admin(
        "ops@example.org", "Someone Else", password, get_sessionmaker()
    )
    assert second == 1
    assert "email: already used" in capsys.readouterr().err

    async with get_sessionmaker()() as session:
        orgs = (
            (
                await session.execute(
                    select(Organization).where(Organization.type == OrgType.PLATFORM)
                )
            )
            .scalars()
            .all()
        )
        users = (
            (await session.execute(select(User).where(User.email == "ops@example.org")))
            .scalars()
            .all()
        )
        ledger = await session.scalar(select(func.count()).select_from(LedgerEntry))
    assert len(orgs) == 1
    assert orgs[0].status == OrgStatus.APPROVED
    assert [u.role for u in users] == [UserRole.PLATFORM_ADMIN]
    assert ledger == 0  # operator command: no ledger entry


@pytest.mark.committing
async def test_create_platform_admin_refuses_mismatched_passwords() -> None:
    answers = iter(["platform-password-123", "different-password-456"])
    result = await run_create_platform_admin(
        "ops2@example.org", "Platform Operator", lambda _p: next(answers), get_sessionmaker()
    )
    assert result == 1
    async with get_sessionmaker()() as session:
        assert await session.scalar(select(func.count()).select_from(User)) == 0


# ---- case-insensitive names enforced by the database (schema v1.4) ----------------------


@pytest.mark.committing
async def test_concurrent_same_name_different_case_one_conflict(client: AsyncClient) -> None:
    responses = await asyncio.gather(
        client.post(REQUESTS, json=request_body("Party X Demo", "PARTY", "B", "x1@example.org")),
        client.post(REQUESTS, json=request_body("party x demo", "PARTY", "C", "x2@example.org")),
    )
    assert sorted(r.status_code for r in responses) == [201, 409]
    (conflict,) = [r for r in responses if r.status_code == 409]
    assert error(conflict)["details"] == [{"field": "name", "issue": "already taken"}]
    async with get_sessionmaker()() as session:
        count = await session.scalar(select(func.count()).select_from(Organization))
    assert count == 1


async def test_name_index_violation_maps_to_name_conflict(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Skip the service pre-check so only the lower(name) unique index can catch the duplicate.
    async def never_taken(_session: object, _name: str) -> bool:
        return False

    assert (
        await client.post(REQUESTS, json=request_body("Observer Group Lagos"))
    ).status_code == 201
    monkeypatch.setattr(orgs_repo, "name_taken", never_taken)
    response = await client.post(
        REQUESTS, json=request_body("OBSERVER GROUP LAGOS", email="second@example.org")
    )
    assert response.status_code == 409
    assert error(response)["details"] == [{"field": "name", "issue": "already taken"}]
