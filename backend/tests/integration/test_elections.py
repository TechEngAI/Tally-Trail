"""BE-07: GET /elections/current, POST and PATCH /platform/elections."""

from datetime import datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.time import utcnow
from app.db.models import LedgerEntry
from tests.db import get_sessionmaker
from tests.factories import DEFAULT_PASSWORD, auth_header, login, make_election, make_platform_admin

CURRENT = "/api/v1/elections/current"
ELECTIONS = "/api/v1/platform/elections"
ELECTION_KEYS = {
    "id", "name", "polls_open_at", "polls_close_at", "roster_freeze_at",
    "auto_reveal_after_hours", "phase",
}  # fmt: skip

# Times are relative to now, so PATCH tests always run before polling opens (an election 30 days
# ahead, polls 07:30-13:30 UTC on that day).
OPEN = (utcnow() + timedelta(days=30)).replace(hour=7, minute=30, second=0, microsecond=0)
CLOSE = OPEN + timedelta(hours=6)
FREEZE = OPEN - timedelta(hours=48)
LATER_CLOSE = OPEN + timedelta(hours=7, minutes=30)


def z(moment: datetime) -> str:
    """Request form: 2026-12-14T07:30:00Z."""
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def out(moment: datetime) -> str:
    """Response form (contract §1.1): 2026-12-14T07:30:00.000000Z."""
    return moment.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def plus1(moment: datetime) -> str:
    """The same instant written with a +01:00 offset (West Africa Time)."""
    return (moment + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S+01:00")


OPEN_OUT, CLOSE_OUT, FREEZE_OUT = out(OPEN), out(CLOSE), out(FREEZE)
EARLY = z(OPEN - timedelta(minutes=90))
LATE = z(OPEN + timedelta(minutes=90))
OPEN_NAIVE = OPEN.strftime("%Y-%m-%dT%H:%M:%S")
EARLIER_FREEZE = z(OPEN - timedelta(days=4))

BODY = {
    "name": "Demo Governorship Election 2026",
    "polls_open_at": z(OPEN),
    "polls_close_at": z(CLOSE),
    "roster_freeze_at": None,
    "auto_reveal_after_hours": 24,
}


@pytest.fixture
async def platform(client: AsyncClient) -> dict[str, str]:
    admin = await make_platform_admin()
    return auth_header(await login(client, admin.email or "", DEFAULT_PASSWORD))


async def ledger(event_type: str) -> list[LedgerEntry]:
    async with get_sessionmaker()() as session:
        result = await session.execute(
            select(LedgerEntry).where(LedgerEntry.event_type == event_type)
        )
        return list(result.scalars())


def error(response: Any) -> dict[str, Any]:
    body: dict[str, Any] = response.json()["error"]
    return body


# ---- GET /elections/current ---------------------------------------------------------------


async def test_current_election_404_when_none(client: AsyncClient) -> None:
    response = await client.get(CURRENT)
    assert response.status_code == 404
    assert error(response)["code"] == "NOT_FOUND"


async def test_current_election_public_body_matches_contract(client: AsyncClient) -> None:
    election = await make_election(phase="POLLING")
    response = await client.get(CURRENT)  # no token: public
    assert response.status_code == 200
    body = response.json()
    assert set(body) == ELECTION_KEYS
    assert body["id"] == str(election.id)
    assert body["phase"] == "POLLING"
    assert body["auto_reveal_after_hours"] == 24
    for key in ("polls_open_at", "polls_close_at", "roster_freeze_at"):
        assert body[key].endswith("Z") and len(body[key]) == 27


@pytest.mark.parametrize("phase", ["BEFORE_FREEZE", "FROZEN", "POLLING", "CLOSED"])
async def test_factory_phase_shortcut(client: AsyncClient, phase: Any) -> None:
    await make_election(phase=phase)
    assert (await client.get(CURRENT)).json()["phase"] == phase


# ---- POST /platform/elections ---------------------------------------------------------------


async def test_create_defaults_freeze_to_48h_before_open(
    client: AsyncClient, platform: dict[str, str]
) -> None:
    response = await client.post(ELECTIONS, json=BODY, headers=platform)
    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == ELECTION_KEYS
    assert body["roster_freeze_at"] == FREEZE_OUT
    assert body["polls_open_at"] == OPEN_OUT

    (entry,) = await ledger("ELECTION_CREATED")
    assert entry.payload == {
        "election_id": body["id"],
        "name": "Demo Governorship Election 2026",
        "polls_open_at": OPEN_OUT,
        "polls_close_at": CLOSE_OUT,
        "roster_freeze_at": FREEZE_OUT,
        "auto_reveal_after_hours": 24,
    }


async def test_create_stores_offsets_as_utc(client: AsyncClient, platform: dict[str, str]) -> None:
    body = {
        **BODY,
        "polls_open_at": plus1(OPEN),
        "polls_close_at": plus1(CLOSE),
    }
    response = await client.post(ELECTIONS, json=body, headers=platform)
    assert response.json()["polls_open_at"] == OPEN_OUT


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"polls_close_at": z(OPEN)}, "polls_close_at"),  # close == open
        ({"polls_close_at": EARLY}, "polls_close_at"),  # close < open
        ({"roster_freeze_at": z(OPEN)}, "roster_freeze_at"),  # freeze == open
        ({"roster_freeze_at": LATE}, "roster_freeze_at"),  # freeze > open
    ],
)
async def test_create_rejects_bad_order(
    client: AsyncClient, platform: dict[str, str], changes: dict[str, str], field: str
) -> None:
    response = await client.post(ELECTIONS, json={**BODY, **changes}, headers=platform)
    assert response.status_code == 422
    assert error(response)["details"][0]["field"] == field


async def test_create_rejects_naive_datetime(client: AsyncClient, platform: dict[str, str]) -> None:
    response = await client.post(
        ELECTIONS, json={**BODY, "polls_open_at": OPEN_NAIVE}, headers=platform
    )
    assert response.status_code == 422
    assert error(response)["details"][0]["field"] == "polls_open_at"


@pytest.mark.parametrize("hours", [0, 169])
async def test_create_rejects_reveal_hours_out_of_range(
    client: AsyncClient, platform: dict[str, str], hours: int
) -> None:
    response = await client.post(
        ELECTIONS, json={**BODY, "auto_reveal_after_hours": hours}, headers=platform
    )
    assert response.status_code == 422
    assert error(response)["details"][0]["field"] == "auto_reveal_after_hours"


async def test_second_election_conflict(client: AsyncClient, platform: dict[str, str]) -> None:
    assert (await client.post(ELECTIONS, json=BODY, headers=platform)).status_code == 201
    second = await client.post(ELECTIONS, json=BODY, headers=platform)
    assert second.status_code == 409
    assert error(second)["code"] == "CONFLICT"


# ---- PATCH /platform/elections/{id} ---------------------------------------------------------


async def test_patch_changes_times_before_polling_and_writes_changes_payload(
    client: AsyncClient, platform: dict[str, str]
) -> None:
    created = (await client.post(ELECTIONS, json=BODY, headers=platform)).json()
    response = await client.patch(
        f"{ELECTIONS}/{created['id']}",
        json={"polls_close_at": z(LATER_CLOSE), "auto_reveal_after_hours": 12},
        headers=platform,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["polls_close_at"] == out(LATER_CLOSE)
    assert body["auto_reveal_after_hours"] == 12
    assert body["roster_freeze_at"] == created["roster_freeze_at"]  # omitted = unchanged

    (entry,) = await ledger("ELECTION_UPDATED")
    assert entry.payload == {
        "election_id": created["id"],
        "changes": {
            "polls_close_at": {
                "old": CLOSE_OUT,
                "new": out(LATER_CLOSE),
            },
            "auto_reveal_after_hours": {"old": 24, "new": 12},
        },
    }


async def test_patch_null_freeze_resets_to_48h_before_open(
    client: AsyncClient, platform: dict[str, str]
) -> None:
    created = (
        await client.post(
            ELECTIONS, json={**BODY, "roster_freeze_at": EARLIER_FREEZE}, headers=platform
        )
    ).json()
    response = await client.patch(
        f"{ELECTIONS}/{created['id']}", json={"roster_freeze_at": None}, headers=platform
    )
    assert response.json()["roster_freeze_at"] == FREEZE_OUT


async def test_patch_revalidates_merged_order(
    client: AsyncClient, platform: dict[str, str]
) -> None:
    created = (await client.post(ELECTIONS, json=BODY, headers=platform)).json()
    response = await client.patch(
        f"{ELECTIONS}/{created['id']}",
        json={"polls_open_at": z(CLOSE + timedelta(minutes=30))},  # after the unchanged close
        headers=platform,
    )
    assert response.status_code == 422
    assert error(response)["details"][0]["field"] == "polls_close_at"


async def test_patch_times_during_polling_returns_election_not_active(
    client: AsyncClient, platform: dict[str, str]
) -> None:
    election = await make_election(phase="POLLING")
    for body in ({"polls_close_at": "2030-01-01T00:00:00Z"}, {"auto_reveal_after_hours": 2}):
        response = await client.patch(f"{ELECTIONS}/{election.id}", json=body, headers=platform)
        assert response.status_code == 409
        assert error(response)["code"] == "ELECTION_NOT_ACTIVE"


async def test_patch_times_when_closed_returns_election_not_active(
    client: AsyncClient, platform: dict[str, str]
) -> None:
    election = await make_election(phase="CLOSED")
    response = await client.patch(
        f"{ELECTIONS}/{election.id}",
        json={"roster_freeze_at": "2020-01-01T00:00:00Z"},
        headers=platform,
    )
    assert error(response)["code"] == "ELECTION_NOT_ACTIVE"


async def test_patch_name_during_polling_allowed(
    client: AsyncClient, platform: dict[str, str]
) -> None:
    election = await make_election(phase="POLLING")
    response = await client.patch(
        f"{ELECTIONS}/{election.id}", json={"name": "Renamed Election"}, headers=platform
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Renamed Election"
    (entry,) = await ledger("ELECTION_UPDATED")
    assert entry.payload["changes"] == {
        "name": {"old": "Demo Governorship Election 2026", "new": "Renamed Election"}
    }


async def test_patch_no_change_writes_no_ledger(
    client: AsyncClient, platform: dict[str, str]
) -> None:
    created = (await client.post(ELECTIONS, json=BODY, headers=platform)).json()
    for body in ({}, {"name": BODY["name"], "polls_open_at": plus1(OPEN)}):
        response = await client.patch(f"{ELECTIONS}/{created['id']}", json=body, headers=platform)
        assert response.status_code == 200
    assert await ledger("ELECTION_UPDATED") == []


async def test_patch_unknown_election_is_not_found(
    client: AsyncClient, platform: dict[str, str]
) -> None:
    response = await client.patch(
        f"{ELECTIONS}/00000000-0000-4000-8000-000000000000", json={}, headers=platform
    )
    assert response.status_code == 404
