"""Raw-SQL inserts for database rule tests (no services involved)."""

import secrets
import uuid
from datetime import timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.factories import future_polls_open

OPEN = future_polls_open()  # relative to now: never in the past


async def insert_org(
    conn: AsyncConnection, name: str, org_type: str = "INEC", label: str | None = None
) -> uuid.UUID:
    row = await conn.execute(
        text(
            "INSERT INTO organizations (name, type, party_label) "
            "VALUES (:name, CAST(:type AS org_type), :label) RETURNING id"
        ),
        {"name": name, "type": org_type, "label": label},
    )
    return uuid.UUID(str(row.scalar_one()))


async def insert_user(
    conn: AsyncConnection, org_id: uuid.UUID, role: str = "ORG_ADMIN"
) -> uuid.UUID:
    prefix = "OFF" if role == "OFFICER" else "ADM"
    row = await conn.execute(
        text(
            "INSERT INTO users (org_id, role, email, display_name, pseudonym, password_hash) "
            "VALUES (:org, CAST(:role AS user_role), :email, 'Test Person', :pse, 'x') "
            "RETURNING id"
        ),
        {
            "org": org_id,
            "role": role,
            "email": f"{secrets.token_hex(4)}@example.org",
            "pse": f"{prefix}-{secrets.token_hex(3)}",
        },
    )
    return uuid.UUID(str(row.scalar_one()))


async def insert_election(conn: AsyncConnection) -> uuid.UUID:
    row = await conn.execute(
        text(
            "INSERT INTO elections (name, polls_open_at, polls_close_at, roster_freeze_at) "
            "VALUES ('Test election', :open, :close, :freeze) RETURNING id"
        ),
        {"open": OPEN, "close": OPEN + timedelta(hours=6), "freeze": OPEN - timedelta(hours=48)},
    )
    return uuid.UUID(str(row.scalar_one()))


async def insert_invite(
    conn: AsyncConnection,
    org_id: uuid.UUID,
    election_id: uuid.UUID,
    proposed_by: uuid.UUID,
    approved_by: uuid.UUID | None = None,
    status: str = "PROPOSED",
    pu_id: str = "SIM-00001",
) -> uuid.UUID:
    row = await conn.execute(
        text(
            "INSERT INTO invites (election_id, org_id, role, invitee_name, invitee_phone, pu_id, "
            "code_hash, status, proposed_by, approved_by, expires_at) "
            "VALUES (:election, :org, 'OFFICER', 'Invitee', '+2348030000001', :pu, :code, "
            "CAST(:status AS invite_status), :proposed, :approved, :expires) RETURNING id"
        ),
        {
            "election": election_id,
            "org": org_id,
            "pu": pu_id,
            "code": None if status == "PROPOSED" else secrets.token_hex(32),
            "status": status,
            "proposed": proposed_by,
            "approved": approved_by,
            "expires": OPEN,
        },
    )
    return uuid.UUID(str(row.scalar_one()))


async def insert_assignment(
    conn: AsyncConnection,
    election_id: uuid.UUID,
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    invite_id: uuid.UUID,
    pu_id: str = "SIM-00001",
) -> uuid.UUID:
    row = await conn.execute(
        text(
            "INSERT INTO assignments (election_id, org_id, user_id, pu_id, invite_id) "
            "VALUES (:e, :o, :u, :pu, :i) RETURNING id"
        ),
        {"e": election_id, "o": org_id, "u": user_id, "pu": pu_id, "i": invite_id},
    )
    return uuid.UUID(str(row.scalar_one()))
