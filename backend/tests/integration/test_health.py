import uuid
from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import create_async_engine

from app.api.deps import get_db_engine
from app.core.config import get_settings
from app.main import create_app


async def test_health_returns_contract_body(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "db": "ok",
        "queue_depth": 0,
        "version": get_settings().app_version,
    }


async def test_health_is_degraded_when_database_is_down() -> None:
    app = create_app()
    broken = create_async_engine("postgresql+asyncpg://nobody:nothing@127.0.0.1:1/none")
    app.dependency_overrides[get_db_engine] = lambda: broken
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        response = await c.get("/api/v1/health")
    await broken.dispose()
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["db"] == "down"


async def test_every_response_has_request_id(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")
    uuid.UUID(response.headers["x-request-id"])
    missing = await client.get("/api/v1/does-not-exist")
    uuid.UUID(missing.headers["x-request-id"])


async def test_incoming_valid_request_id_is_echoed(client: AsyncClient) -> None:
    request_id = str(uuid.uuid4())
    response = await client.get("/api/v1/health", headers={"X-Request-ID": request_id})
    assert response.headers["x-request-id"] == request_id


async def test_invalid_incoming_request_id_is_replaced(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health", headers={"X-Request-ID": "not-a-uuid"})
    assert response.headers["x-request-id"] != "not-a-uuid"
    uuid.UUID(response.headers["x-request-id"])


class _PinBody(BaseModel):
    pin: str
    count: int


@pytest.fixture
async def app_with_test_routes() -> AsyncIterator[FastAPI]:
    app = create_app()

    @app.post("/api/v1/_test/validate")
    async def validate(body: _PinBody) -> dict[str, str]:
        return {"pin": body.pin}

    @app.get("/api/v1/_test/boom")
    async def boom() -> None:
        raise RuntimeError("secret internal detail")

    yield app


async def test_validation_error_shape(app_with_test_routes: FastAPI) -> None:
    transport = ASGITransport(app=app_with_test_routes)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        response = await c.post("/api/v1/_test/validate", json={"count": "many"})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_FAILED"
    assert error["request_id"] == response.headers["x-request-id"]
    fields = {d["field"] for d in error["details"]}
    assert fields == {"pin", "count"}
    assert all(d["issue"] for d in error["details"])


async def test_unknown_route_returns_not_found_shape(client: AsyncClient) -> None:
    response = await client.get("/api/v1/nope")
    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "NOT_FOUND"
    assert error["request_id"] == response.headers["x-request-id"]
    assert error["details"] is None


async def test_wrong_method_returns_not_found_shape(client: AsyncClient) -> None:
    response = await client.delete("/api/v1/health")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


async def test_unhandled_error_returns_internal_without_details(
    app_with_test_routes: FastAPI,
) -> None:
    transport = ASGITransport(app=app_with_test_routes)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        response = await c.get("/api/v1/_test/boom")
    assert response.status_code == 500
    error = response.json()["error"]
    assert error["code"] == "INTERNAL"
    assert error["details"] is None
    assert "secret internal detail" not in response.text
    assert error["request_id"] == response.headers["x-request-id"]


async def test_openapi_is_served(client: AsyncClient) -> None:
    response = await client.get("/api/v1/openapi.json")
    assert response.status_code == 200
