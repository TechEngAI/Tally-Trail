"""Every /api/v1 route declares its access once, and it matches contract §13 (app.api.permissions).

Later tasks add routes; these tests then cover them automatically. PERMISSIONS entries without a
route are reported as "not built yet" skips.
"""

import re
import uuid
from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, RouteContext, iter_route_contexts
from httpx import ASGITransport, AsyncClient

from app.api.access import OfficerDep, OrgAdminDep, PublicAccess, RoleAccess, public
from app.api.permissions import PERMISSIONS, PUBLIC, Access
from app.db.enums import OrgStatus, OrgType, UserRole
from tests.db import create_app
from tests.factories import (
    DEFAULT_PASSWORD,
    DEFAULT_PIN,
    auth_header,
    future_polls_open,
    login,
    make_org,
    make_user,
)

ACCESS_ERROR_CODES = {"AUTH_REQUIRED", "FORBIDDEN", "ORG_PENDING"}
CALLERS = ("none", "OFFICER", "ORG_ADMIN", "PLATFORM_ADMIN")

# Minimal bodies so allowed callers get past body validation where it matters. Anything not
# listed gets {} (POST/PATCH) or no body. 404/409/422 are fine: only access is under test.
BODIES: dict[tuple[str, str], dict[str, Any]] = {
    ("POST", "/api/v1/auth/login"): {"identifier": "nobody@example.org", "secret": "x"},
    ("POST", "/api/v1/auth/refresh"): {"refresh_token": "not-a-token"},
    ("POST", "/api/v1/auth/logout"): {"refresh_token": "not-a-token"},
    ("POST", "/api/v1/orgs/requests"): {
        "name": "Matrix Observer Group",
        "type": "OBSERVER",
        "party_label": None,
        "admin": {
            "display_name": "Matrix Admin",
            "email": "matrix-admin@example.org",
            "password": "matrix-password-123",
        },
    },
    ("POST", "/api/v1/platform/orgs/{org_id}/suspend"): {"reason": "Suspended for matrix test"},
    ("POST", "/api/v1/platform/elections"): {
        "name": "Matrix Election",
        "polls_open_at": future_polls_open().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "polls_close_at": (future_polls_open() + timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "roster_freeze_at": None,
        "auto_reveal_after_hours": 24,
    },
    ("POST", "/api/v1/org/invites"): {
        "role": "ORG_ADMIN",
        "invitee_name": "Matrix Invitee",
        "invitee_email": "matrix-invitee@example.org",
        "invitee_phone": None,
        "reason": None,
    },
    ("POST", "/api/v1/invites/accept"): {"code": "TT-0000-0000-0000", "secret": "482913"},
    ("POST", "/api/v1/devices"): {
        "public_key_jwk": {
            "kty": "EC",
            "crv": "P-256",
            "x": "f83OJ3D2xF1Bg8vub9tLe1gHMzV76e8Tus9uPHvRVEU",
            "y": "x_FEzRu9m36HLN_tue659LNpXW6pCyStikYjKIWI5a0",
        }
    },
    ("POST", "/api/v1/org/assignments/{assignment_id}/revoke"): {"reason": "Matrix revoke reason"},
    ("POST", "/api/v1/units/{pu_id}/closure-confirmations"): {"verdict": "CONFIRM"},
}
# Officers act for an organisation type; a route's allowed officers are called from that type,
# so the role check is what the matrix sees (a wrong source type is FORBIDDEN by design).
OFFICER_ORG_TYPE = {("POST", "/api/v1/units/{pu_id}/close"): OrgType.INEC}


def access_dependencies(route: RouteContext) -> list[PublicAccess | RoleAccess]:
    dependant: Dependant | None = route.dependant
    if dependant is None:
        return []
    return [
        dep.call
        for dep in dependant.dependencies
        if isinstance(dep.call, PublicAccess | RoleAccess)
    ]


def declared_access(route: RouteContext) -> Access:
    (dep,) = access_dependencies(route)
    return PUBLIC if isinstance(dep, PublicAccess) else dep.access_roles


def api_routes(app: FastAPI) -> list[tuple[str, str, RouteContext]]:
    """Every effective API route with its full path.

    FastAPI 0.168 keeps included routers nested (app.routes holds a private _IncludedRouter),
    so routes are walked with the public iter_route_contexts, which applies router prefixes.
    """
    routes = []
    for context in iter_route_contexts(app.routes):
        path = context.path
        if not isinstance(context.original_route, APIRoute) or path is None:
            continue
        if path.startswith("/api/v1/"):
            for method in sorted((context.methods or set()) - {"HEAD"}):
                routes.append((method, path, context))
    return routes


APP = create_app()
IMPLEMENTED = api_routes(APP)
IMPLEMENTED_KEYS = {(method, path) for method, path, _ in IMPLEMENTED}
ROLE_WRITE_ROUTES = [
    (method, path)
    for method, path, route in IMPLEMENTED
    if method not in {"GET", "HEAD"} and declared_access(route) != PUBLIC
]


def concrete(path: str) -> str:
    return re.sub(
        r"\{(\w+)\}",
        lambda m: "SIM-00012" if m.group(1) == "pu_id" else str(uuid.uuid4()),
        path,
    )


async def call(client: AsyncClient, method: str, path: str, headers: dict[str, str]) -> Any:
    body = BODIES.get((method, path), {} if method in {"POST", "PATCH", "PUT"} else None)
    return await client.request(method, concrete(path), json=body, headers=headers)


def error_code(response: Any) -> str | None:
    if response.status_code < 400:
        return None
    try:
        return str(response.json()["error"]["code"])
    except (ValueError, KeyError, TypeError):
        return None


async def caller_headers(
    client: AsyncClient,
    caller: str,
    status: OrgStatus,
    officer_org_type: OrgType = OrgType.OBSERVER,
) -> dict[str, str]:
    if caller == "none":
        return {}
    if caller == "PLATFORM_ADMIN":
        org = await make_org(OrgType.PLATFORM, status=OrgStatus.APPROVED)
        user = await make_user(org, UserRole.PLATFORM_ADMIN)
        tokens = await login(client, user.email or "", DEFAULT_PASSWORD)
    elif caller == "ORG_ADMIN":
        org = await make_org(OrgType.INEC, status=status)
        user = await make_user(org, UserRole.ORG_ADMIN)
        tokens = await login(client, user.email or "", DEFAULT_PASSWORD)
    else:
        org = await make_org(officer_org_type, status=status)
        user = await make_user(org, UserRole.OFFICER)
        tokens = await login(client, user.phone or "", DEFAULT_PIN)
    return auth_header(tokens)


# ---- declarations --------------------------------------------------------------------


def test_route_discovery_finds_the_known_routes() -> None:
    # Guards against the walk silently finding nothing, which would make every test below pass.
    assert {
        ("GET", "/api/v1/health"),
        ("POST", "/api/v1/auth/login"),
        ("POST", "/api/v1/auth/refresh"),
        ("POST", "/api/v1/auth/logout"),
        ("GET", "/api/v1/me"),
    } <= IMPLEMENTED_KEYS


def declaration_problems(app: FastAPI) -> list[str]:
    return [
        f"{method} {path}: {len(access_dependencies(route))} access declarations"
        for method, path, route in api_routes(app)
        if len(access_dependencies(route)) != 1
    ]


def consistency_problems(app: FastAPI) -> list[str]:
    problems = []
    for method, path, route in api_routes(app):
        if len(access_dependencies(route)) != 1:
            continue  # reported by declaration_problems
        if (method, path) not in PERMISSIONS:
            problems.append(f"{method} {path}: not in contract §13 (app.api.permissions)")
        elif declared_access(route) != PERMISSIONS[(method, path)]:
            problems.append(
                f"{method} {path}: declared {declared_access(route)}, "
                f"contract says {PERMISSIONS[(method, path)]}"
            )
    return problems


def test_every_route_declares_access_exactly_once() -> None:
    problems = declaration_problems(APP)
    assert not problems, "\n".join(problems)


def test_declared_access_matches_contract_matrix() -> None:
    problems = consistency_problems(APP)
    assert not problems, "\n".join(problems)


def test_checks_catch_undeclared_double_and_mismatched_routes() -> None:
    app = create_app()

    @app.get("/api/v1/_test/undeclared")
    async def undeclared() -> None:
        return None

    @app.post("/api/v1/_test/double", dependencies=[public()])
    async def double(principal: OrgAdminDep) -> None:
        return None

    @app.get("/api/v1/_test/not-in-contract", dependencies=[public()])
    async def not_in_contract() -> None:
        return None

    declarations = "\n".join(declaration_problems(app))
    assert "GET /api/v1/_test/undeclared: 0 access declarations" in declarations
    assert "POST /api/v1/_test/double: 2 access declarations" in declarations
    assert "GET /api/v1/_test/not-in-contract: not in contract" in "\n".join(
        consistency_problems(app)
    )


def test_consistency_check_catches_wrong_roles() -> None:
    app = create_app()
    app.router.routes.clear()

    @app.get("/api/v1/me")
    async def me_for_officers_only(principal: OfficerDep) -> None:
        return None

    (problem,) = consistency_problems(app)
    assert problem.startswith("GET /api/v1/me: declared")


@pytest.mark.parametrize(("method", "path"), sorted(PERMISSIONS), ids=lambda v: str(v))
def test_contract_endpoint_is_built(method: str, path: str) -> None:
    if (method, path) not in IMPLEMENTED_KEYS:
        pytest.skip(f"not built yet: {method} {path}")


# ---- behaviour -----------------------------------------------------------------------


@pytest.mark.parametrize("caller", CALLERS)
@pytest.mark.parametrize(("method", "path"), sorted(IMPLEMENTED_KEYS))
async def test_route_access_behaviour(
    client: AsyncClient, method: str, path: str, caller: str
) -> None:
    org_type = OFFICER_ORG_TYPE.get((method, path), OrgType.OBSERVER)
    headers = await caller_headers(client, caller, OrgStatus.APPROVED, org_type)
    response = await call(client, method, path, headers)
    expected = PERMISSIONS[(method, path)]
    code = error_code(response)

    if expected == PUBLIC:
        assert code not in ACCESS_ERROR_CODES, response.text
    elif caller == "none":
        assert response.status_code == 401
        assert code == "AUTH_REQUIRED"
    elif UserRole(caller) not in expected:
        assert response.status_code == 403
        assert code == "FORBIDDEN"
    else:
        assert response.status_code not in (401, 403), response.text


@pytest.mark.parametrize("caller", ["ORG_ADMIN", "OFFICER"])
@pytest.mark.parametrize(("method", "path"), ROLE_WRITE_ROUTES)
async def test_pending_org_writes_are_refused_on_every_role_route(
    client: AsyncClient, method: str, path: str, caller: str
) -> None:
    if UserRole(caller) not in PERMISSIONS[(method, path)]:
        pytest.skip(f"{caller} may not call {method} {path} at all")
    headers = await caller_headers(client, caller, OrgStatus.PENDING)
    response = await call(client, method, path, headers)
    assert response.status_code == 403
    assert error_code(response) == "ORG_PENDING"


# ---- pending organisations (test-only routes) -------------------------------------------


def app_with_test_routes() -> FastAPI:
    app = create_app()

    @app.post("/api/v1/_test/admin-write")
    async def admin_write(principal: OrgAdminDep) -> dict[str, str]:
        return {"pseudonym": principal.pseudonym}

    @app.get("/api/v1/_test/admin-read")
    async def admin_read(principal: OrgAdminDep) -> dict[str, str]:
        return {"pseudonym": principal.pseudonym}

    @app.post("/api/v1/_test/officer-write")
    async def officer_write(principal: OfficerDep) -> dict[str, str]:
        return {"pseudonym": principal.pseudonym}

    return app


async def test_pending_org_admin_write_returns_org_pending(client: AsyncClient) -> None:
    pending = await caller_headers(client, "ORG_ADMIN", OrgStatus.PENDING)
    approved = await caller_headers(client, "ORG_ADMIN", OrgStatus.APPROVED)
    transport = ASGITransport(app=app_with_test_routes())
    async with AsyncClient(transport=transport, base_url="http://test") as test_client:
        refused = await test_client.post("/api/v1/_test/admin-write", headers=pending)
        assert refused.status_code == 403
        assert error_code(refused) == "ORG_PENDING"
        # Reads stay allowed, so a pending admin can see their status.
        assert (
            await test_client.get("/api/v1/_test/admin-read", headers=pending)
        ).status_code == 200
        assert (
            await test_client.post("/api/v1/_test/admin-write", headers=approved)
        ).status_code == 200


async def test_pending_org_officer_write_returns_org_pending(client: AsyncClient) -> None:
    pending = await caller_headers(client, "OFFICER", OrgStatus.PENDING)
    transport = ASGITransport(app=app_with_test_routes())
    async with AsyncClient(transport=transport, base_url="http://test") as test_client:
        refused = await test_client.post("/api/v1/_test/officer-write", headers=pending)
    assert refused.status_code == 403
    assert error_code(refused) == "ORG_PENDING"


async def test_wrong_role_is_forbidden_before_pending_check(client: AsyncClient) -> None:
    pending_officer = await caller_headers(client, "OFFICER", OrgStatus.PENDING)
    transport = ASGITransport(app=app_with_test_routes())
    async with AsyncClient(transport=transport, base_url="http://test") as test_client:
        response = await test_client.post("/api/v1/_test/admin-write", headers=pending_officer)
    assert error_code(response) == "FORBIDDEN"


async def test_pending_org_can_still_logout(client: AsyncClient) -> None:
    org = await make_org(OrgType.OBSERVER, status=OrgStatus.PENDING)
    await make_user(org, email="pending-admin@example.org")
    tokens = await login(client, "pending-admin@example.org", DEFAULT_PASSWORD)
    response = await client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": tokens["refresh_token"]},
        headers=auth_header(tokens),
    )
    assert response.status_code == 204
    refresh = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert refresh.status_code == 401


def test_allow_requires_a_role() -> None:
    with pytest.raises(ValueError):
        RoleAccess(frozenset())
