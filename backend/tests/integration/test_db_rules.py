"""Database-level rules from docs/schema.sql, exercised with raw inserts."""

import secrets

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.db.session import get_engine
from tests.integration.db_helpers import (
    insert_assignment,
    insert_election,
    insert_invite,
    insert_org,
    insert_user,
)


async def test_invite_self_approval_rejected_by_db() -> None:
    async with get_engine().begin() as conn:
        org = await insert_org(conn, "INEC Demo")
        admin = await insert_user(conn, org)
        other_admin = await insert_user(conn, org)
        election = await insert_election(conn)
        # A different approver is fine.
        await insert_invite(conn, org, election, admin, approved_by=other_admin, status="APPROVED")

    with pytest.raises(IntegrityError, match="different_approver"):
        async with get_engine().begin() as conn:
            await insert_invite(conn, org, election, admin, approved_by=admin, status="APPROVED")


async def test_second_active_assignment_rejected() -> None:
    async with get_engine().begin() as conn:
        org = await insert_org(conn, "Party A Demo", "PARTY", "A")
        admin = await insert_user(conn, org)
        first = await insert_user(conn, org, "OFFICER")
        second = await insert_user(conn, org, "OFFICER")
        election = await insert_election(conn)
        invite1 = await insert_invite(conn, org, election, admin)
        invite2 = await insert_invite(conn, org, election, admin)
        assignment = await insert_assignment(conn, election, org, first, invite1)

    with pytest.raises(IntegrityError, match="assignments_one_active"):
        async with get_engine().begin() as conn:
            await insert_assignment(conn, election, org, second, invite2)

    # After revoking the first, a new active assignment is allowed.
    async with get_engine().begin() as conn:
        await conn.execute(
            text("UPDATE assignments SET revoked_at = now() WHERE id = :id"), {"id": assignment}
        )
        await insert_assignment(conn, election, org, second, invite2)


async def test_second_active_device_rejected() -> None:
    insert_device = text(
        "INSERT INTO devices (user_id, public_key_jwk, key_fingerprint) "
        "VALUES (:u, CAST(:jwk AS jsonb), :fp)"
    )
    jwk = '{"kty":"EC","crv":"P-256","x":"x","y":"y"}'
    async with get_engine().begin() as conn:
        org = await insert_org(conn, "INEC Demo")
        officer = await insert_user(conn, org, "OFFICER")
        await conn.execute(insert_device, {"u": officer, "jwk": jwk, "fp": secrets.token_hex(8)})

    with pytest.raises(IntegrityError, match="devices_one_active"):
        async with get_engine().begin() as conn:
            await conn.execute(
                insert_device, {"u": officer, "jwk": jwk, "fp": secrets.token_hex(8)}
            )


async def test_ledger_update_and_delete_rejected() -> None:
    async with get_engine().begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO ledger_entries (event_type, actor, payload, payload_sha256, "
                "prev_hash, entry_hash, key_id, server_sig) "
                "VALUES ('LOGIN', 'system', '{}', :h, :z, :e, 'srv-test', 'sig')"
            ),
            {"h": "a" * 64, "z": "0" * 64, "e": "b" * 64},
        )

    with pytest.raises(DBAPIError, match="append-only"):
        async with get_engine().begin() as conn:
            await conn.execute(text("UPDATE ledger_entries SET actor = 'OFF-000000'"))
    with pytest.raises(DBAPIError, match="append-only"):
        async with get_engine().begin() as conn:
            await conn.execute(text("DELETE FROM ledger_entries"))


async def test_same_image_same_unit_rejected_other_unit_allowed() -> None:
    insert_upload = text(
        "INSERT INTO uploads (election_id, pu_id, org_id, source, client_capture_id, image_path, "
        "image_content_type, image_sha256, image_phash) "
        "VALUES (:e, :pu, :o, 'IREV_MOCK', gen_random_uuid(), 'x.png', 'image/png', :sha, :ph)"
    )
    sha = "c" * 64
    async with get_engine().begin() as conn:
        org = await insert_org(conn, "INEC Demo")
        election = await insert_election(conn)
        values = {"e": election, "o": org, "sha": sha, "ph": "0" * 16}
        await conn.execute(insert_upload, {**values, "pu": "SIM-00001"})

    with pytest.raises(IntegrityError, match="uploads_sha_unique"):
        async with get_engine().begin() as conn:
            await conn.execute(insert_upload, {**values, "pu": "SIM-00001"})

    async with get_engine().begin() as conn:
        await conn.execute(insert_upload, {**values, "pu": "SIM-00002"})


async def test_party_org_requires_label_and_label_unique() -> None:
    with pytest.raises(IntegrityError, match="party_label_iff_party"):
        async with get_engine().begin() as conn:
            await insert_org(conn, "Party Without Label", "PARTY", None)
    with pytest.raises(IntegrityError, match="party_label_iff_party"):
        async with get_engine().begin() as conn:
            await insert_org(conn, "INEC With Label", "INEC", "B")
    with pytest.raises(IntegrityError, match="party_label_values"):
        async with get_engine().begin() as conn:
            await insert_org(conn, "Party F", "PARTY", "F")

    async with get_engine().begin() as conn:
        await insert_org(conn, "Party A Demo", "PARTY", "A")
        await insert_org(conn, "Party B Demo", "PARTY", "B")
    with pytest.raises(IntegrityError, match="organizations_party_label_unique"):
        async with get_engine().begin() as conn:
            await insert_org(conn, "Party A Again", "PARTY", "A")


async def test_mixed_case_email_rejected_by_db() -> None:
    insert_user_sql = text(
        "INSERT INTO users (org_id, role, email, display_name, pseudonym, password_hash) "
        "VALUES (:org, 'ORG_ADMIN', :email, 'Test Person', :pse, 'x')"
    )
    async with get_engine().begin() as conn:
        org = await insert_org(conn, "INEC Demo")
        admin = await insert_user(conn, org)
        election = await insert_election(conn)
        await conn.execute(
            insert_user_sql, {"org": org, "email": "lower@example.org", "pse": "ADM-0a0a0a"}
        )

    with pytest.raises(IntegrityError, match="ck_users_email_lowercase"):
        async with get_engine().begin() as conn:
            await conn.execute(
                insert_user_sql, {"org": org, "email": "Mixed@Example.org", "pse": "ADM-0b0b0b"}
            )

    with pytest.raises(IntegrityError, match="ck_invites_invitee_email_lowercase"):
        async with get_engine().begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO invites (org_id, role, invitee_name, invitee_email, proposed_by, "
                    "expires_at, election_id) VALUES (:org, 'ORG_ADMIN', 'Tunde', "
                    "'Tunde@Example.org', :admin, now(), :election)"
                ),
                {"org": org, "admin": admin, "election": election},
            )
