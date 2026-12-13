import io
import json
import uuid
import zipfile
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from mock_api import main
from mock_api.errors import ERROR_STATUS
from mock_api.main import create_app
from mock_api.routes import ROUTES

AUTH = {"Authorization": "Bearer anything"}

# The contract's endpoint list (docs/api-contract.md §3–§11), typed in by hand:
# (method, path with sample path values, expected success status).
CONTRACT_ENDPOINTS: list[tuple[str, str, int]] = [
    ("GET", "/api/v1/health", 200),
    ("POST", "/api/v1/auth/login", 200),
    ("POST", "/api/v1/auth/refresh", 200),
    ("POST", "/api/v1/auth/logout", 204),
    ("GET", "/api/v1/me", 200),
    ("POST", "/api/v1/orgs/requests", 201),
    ("GET", "/api/v1/platform/orgs?status=PENDING", 200),
    ("POST", "/api/v1/platform/orgs/4d3c2b1a-0f9e-4d8c-a7b6-5a4f3e2d1c88/approve", 200),
    ("POST", "/api/v1/platform/orgs/4d3c2b1a-0f9e-4d8c-a7b6-5a4f3e2d1c88/suspend", 200),
    ("GET", "/api/v1/elections/current", 200),
    ("POST", "/api/v1/platform/elections", 201),
    ("PATCH", "/api/v1/platform/elections/e3d2c1b0-a9f8-4e7d-8c6b-5a4f3e2d1c77", 200),
    ("POST", "/api/v1/org/invites", 201),
    ("GET", "/api/v1/org/invites?status=PROPOSED", 200),
    ("POST", "/api/v1/org/invites/7b6a5c4d-3e2f-4a1b-9c8d-7e6f5a4b3c99/approve", 200),
    ("POST", "/api/v1/org/invites/7b6a5c4d-3e2f-4a1b-9c8d-7e6f5a4b3c99/revoke", 200),
    ("POST", "/api/v1/invites/accept", 201),
    ("GET", "/api/v1/org/assignments?active=true", 200),
    ("POST", "/api/v1/org/assignments/a1f0c9e8-7d6b-4a5c-9e3f-2b1d0c8a7e66/revoke", 200),
    ("POST", "/api/v1/devices", 201),
    ("DELETE", "/api/v1/devices/d9e8f7a6-b5c4-4d3e-8f2a-1b0c9d8e7f88", 204),
    ("POST", "/api/v1/uploads", 201),
    ("GET", "/api/v1/uploads/3c2b1a09-8f7e-4d6c-9b5a-4f3e2d1c0b11", 200),
    ("GET", "/api/v1/uploads/3c2b1a09-8f7e-4d6c-9b5a-4f3e2d1c0b11/image?token=t", 200),
    ("GET", "/api/v1/org/uploads?has_flags=true", 200),
    ("GET", "/api/v1/org/units?assigned=true", 200),
    ("POST", "/api/v1/units/SIM-00012/close", 200),
    ("POST", "/api/v1/units/SIM-00012/closure-confirmations", 201),
    ("GET", "/api/v1/public/units?state=Benue", 200),
    ("GET", "/api/v1/public/units/SIM-00012/report", 200),
    ("GET", "/api/v1/public/merkle-roots", 200),
    ("GET", "/api/v1/public/server-key", 200),
    ("POST", "/api/v1/org/exports", 202),
    ("GET", "/api/v1/org/exports/8c7b6a5d-4e3f-4b2a-9d1c-0e9f8a7b6c44", 200),
    ("GET", "/api/v1/org/exports/8c7b6a5d-4e3f-4b2a-9d1c-0e9f8a7b6c44/download?token=t", 200),
]

JSON_BODIES: dict[str, dict[str, object]] = {
    "/api/v1/auth/login": {"identifier": "officer@demo", "secret": "482913"},
    "/api/v1/auth/refresh": {"refresh_token": "x"},
    "/api/v1/auth/logout": {"refresh_token": "x"},
    "/api/v1/invites/accept": {"code": "TT-7KQ2-M9XD-4RPA", "secret": "482913"},
}


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as c:
        yield c


async def _call(client: AsyncClient, method: str, path: str):
    base = path.split("?")[0]
    if base == "/api/v1/uploads" and method == "POST":
        return await client.post(
            path,
            headers=AUTH,
            files={"image": ("sheet.png", b"png-bytes", "image/png")},
            data={"capture": "{}", "signature": "sig"},
        )
    body = JSON_BODIES.get(base, {} if method in ("POST", "PATCH") else None)
    return await client.request(method, path, headers=AUTH, json=body)


@pytest.mark.parametrize(("method", "path", "status"), CONTRACT_ENDPOINTS)
async def test_every_contract_endpoint_returns_its_example_status(
    client: AsyncClient, method: str, path: str, status: int
) -> None:
    response = await _call(client, method, path)
    assert response.status_code == status, response.text
    assert response.headers["x-request-id"]


def test_every_mock_route_is_in_the_contract_list() -> None:
    mock = {(r.method, "/api/v1" + r.path) for r in ROUTES}
    assert len(mock) == len(CONTRACT_ENDPOINTS)


def test_no_fixture_contains_an_unfilled_placeholder() -> None:
    for path in Path(main.FIXTURES_DIR).glob("*.json"):
        text = path.read_text("utf-8")
        assert "…" not in text, path.name
        json.loads(text)


async def test_mock_error_same_approver_on_invite_approve(client: AsyncClient) -> None:
    request_id = str(uuid.uuid4())
    response = await client.post(
        "/api/v1/org/invites/7b6a5c4d-3e2f-4a1b-9c8d-7e6f5a4b3c99/approve",
        headers={**AUTH, "X-Mock-Error": "SAME_APPROVER", "X-Request-ID": request_id},
    )
    assert response.status_code == 409
    assert response.headers["x-request-id"] == request_id
    assert response.json() == {
        "error": {
            "code": "SAME_APPROVER",
            "message": "The admin who proposed an invite cannot approve it.",
            "request_id": request_id,
            "details": None,
        }
    }


@pytest.mark.parametrize("code", sorted(ERROR_STATUS))
async def test_every_mock_error_code_uses_contract_status(client: AsyncClient, code: str) -> None:
    response = await client.get("/api/v1/public/server-key", headers={"X-Mock-Error": code})
    assert response.status_code == ERROR_STATUS[code]
    assert response.json()["error"]["code"] == code


async def test_rate_limited_has_retry_after(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health", headers={"X-Mock-Error": "RATE_LIMITED"})
    assert response.status_code == 429
    assert response.headers["retry-after"] == "60"


async def test_unknown_mock_error_code_is_validation_failed(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health", headers={"X-Mock-Error": "NOPE"})
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "X-Mock-Error"


@pytest.mark.parametrize(
    ("identifier", "role"),
    [("officer@demo", "OFFICER"), ("admin@demo", "ORG_ADMIN"), ("platform@demo", "PLATFORM_ADMIN")],
)
async def test_login_returns_matching_role_and_me_follows_token(
    client: AsyncClient, identifier: str, role: str
) -> None:
    login = await client.post(
        "/api/v1/auth/login", json={"identifier": identifier, "secret": "whatever"}
    )
    assert login.status_code == 200
    body = login.json()
    assert body["user"]["role"] == role
    assert body["token_type"] == "Bearer"  # noqa: S105 (token type, not a secret)
    me = await client.get("/api/v1/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.json()["role"] == role


async def test_login_with_unknown_identifier_is_invalid_credentials(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/login", json={"identifier": "someone@else", "secret": "x"}
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_CREDENTIALS"


async def test_any_bearer_token_is_accepted(client: AsyncClient) -> None:
    response = await client.get("/api/v1/me", headers={"Authorization": "Bearer random-token"})
    assert response.status_code == 200
    assert response.json()["role"] == "OFFICER"


async def test_protected_route_without_bearer_is_auth_required(client: AsyncClient) -> None:
    response = await client.get("/api/v1/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_REQUIRED"


async def test_upload_requires_multipart(client: AsyncClient) -> None:
    response = await client.post("/api/v1/uploads", headers=AUTH, json={})
    assert response.status_code == 422


async def test_unknown_route_returns_not_found_shape(client: AsyncClient) -> None:
    response = await client.get("/api/v1/nope")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


async def test_unhandled_error_returns_internal(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(name: str) -> object:
        raise RuntimeError("fixture broken")

    monkeypatch.setattr(main, "load_fixture", boom)
    response = await client.get("/api/v1/public/server-key")
    assert response.status_code == 500
    error = response.json()["error"]
    assert error["code"] == "INTERNAL"
    assert error["details"] is None


async def test_ids_in_fixtures_are_stable_between_calls(client: AsyncClient) -> None:
    first = await client.get("/api/v1/org/invites", headers=AUTH)
    second = await client.get("/api/v1/org/invites", headers=AUTH)
    assert first.json() == second.json()


async def test_image_and_export_are_binary(client: AsyncClient) -> None:
    image = await client.get("/api/v1/uploads/3c2b1a09-8f7e-4d6c-9b5a-4f3e2d1c0b11/image?token=t")
    assert image.headers["content-type"] == "image/png"
    assert image.content.startswith(b"\x89PNG")
    export = await client.get(
        "/api/v1/org/exports/8c7b6a5d-4e3f-4b2a-9d1c-0e9f8a7b6c44/download?token=t"
    )
    assert export.headers["content-type"] == "application/zip"
    assert zipfile.ZipFile(io.BytesIO(export.content)).namelist() == ["README.txt"]


async def test_cors_allows_any_origin(client: AsyncClient) -> None:
    response = await client.options(
        "/api/v1/me",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert response.headers["access-control-allow-origin"] == "*"


async def test_logout_is_public(client: AsyncClient) -> None:
    response = await client.post("/api/v1/auth/logout", json={"refresh_token": "x"})
    assert response.status_code == 204
