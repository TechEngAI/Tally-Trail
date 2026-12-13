"""Initial schema: produces docs/schema.sql exactly.

Order: pgcrypto, enums, tables, the organizations -> users FK, partial/plain indexes,
forbid_change() and the append-only triggers. downgrade() drops everything in reverse.

Revision ID: 0001
Revises:
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ENUMS: dict[str, tuple[str, ...]] = {
    "org_type": ("PLATFORM", "INEC", "PARTY", "OBSERVER"),
    "org_status": ("PENDING", "APPROVED", "SUSPENDED"),
    "user_role": ("PLATFORM_ADMIN", "ORG_ADMIN", "OFFICER"),
    "source_role": ("INEC", "PARTY", "OBSERVER", "IREV_MOCK"),
    "invite_status": ("PROPOSED", "APPROVED", "ACCEPTED", "EXPIRED", "REVOKED"),
    "upload_status": ("QUEUED", "PROCESSING", "EXTRACTED", "FAILED"),
    "flag_status": ("OPEN", "UNDER_REVIEW", "RESOLVED_BENIGN", "ESCALATED"),
    "flag_severity": ("INFO", "LOW", "MEDIUM", "HIGH"),
    "job_status": ("PENDING", "RUNNING", "DONE", "FAILED"),
    "export_status": ("PENDING", "READY", "FAILED"),
}

APPEND_ONLY_TRIGGERS: tuple[tuple[str, str, str], ...] = (
    ("ledger_no_update", "UPDATE OR DELETE", "ledger_entries"),
    ("merkle_no_update", "UPDATE OR DELETE", "merkle_roots"),
    ("merkle_anchors_no_update", "UPDATE OR DELETE", "merkle_anchors"),
    ("flag_events_no_update", "UPDATE OR DELETE", "flag_events"),
    ("flags_no_delete", "DELETE", "flags"),
)


def enum(name: str) -> postgresql.ENUM:
    """Reference an enum type created explicitly below."""
    return postgresql.ENUM(*ENUMS[name], name=name, create_type=False)


def uuid_pk() -> sa.Column[str]:
    return sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False)


def tz(name: str, nullable: bool = True, default_now: bool = False) -> sa.Column[str]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        server_default=sa.text("now()") if default_now else None,
        nullable=nullable,
    )


def created_at() -> sa.Column[str]:
    return tz("created_at", nullable=False, default_now=True)


def jsonb(name: str, nullable: bool) -> sa.Column[str]:
    return sa.Column(name, postgresql.JSONB(astext_type=sa.Text()), nullable=nullable)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")

    for name, labels in ENUMS.items():
        quoted = ", ".join(f"'{label}'" for label in labels)
        op.execute(f"CREATE TYPE {name} AS ENUM ({quoted})")

    # ---- organisations and people --------------------------------------------
    op.create_table(
        "organizations",
        uuid_pk(),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("type", enum("org_type"), nullable=False),
        sa.Column("status", enum("org_status"), server_default=sa.text("'PENDING'"), nullable=False),
        sa.Column("party_label", sa.CHAR(length=1), nullable=True),
        sa.Column("approved_by", sa.Uuid(), nullable=True),
        tz("approved_at"),
        created_at(),
        sa.CheckConstraint(
            "party_label IN ('A','B','C','D','E')",
            name=op.f("ck_organizations_party_label_values"),
        ),
        sa.CheckConstraint(
            "(type = 'PARTY') = (party_label IS NOT NULL)",
            name=op.f("ck_organizations_party_label_iff_party"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organizations")),
        sa.UniqueConstraint("name", name=op.f("uq_organizations_name")),
    )
    op.create_index(
        "organizations_party_label_unique",
        "organizations",
        ["party_label"],
        unique=True,
        postgresql_where=sa.text("party_label IS NOT NULL"),
    )

    op.create_table(
        "users",
        uuid_pk(),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("role", enum("user_role"), nullable=False),
        sa.Column("email", sa.Text(), nullable=True),
        sa.Column("phone", sa.Text(), nullable=True),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("pseudonym", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        tz("last_login_at"),
        created_at(),
        sa.CheckConstraint(
            "pseudonym ~ '^(OFF|ADM)-[0-9a-f]{6}$'", name=op.f("ck_users_pseudonym_format")
        ),
        sa.CheckConstraint(
            "email IS NOT NULL OR phone IS NOT NULL", name=op.f("ck_users_email_or_phone")
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_users_org_id_organizations")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("email", name=op.f("uq_users_email")),
        sa.UniqueConstraint("phone", name=op.f("uq_users_phone")),
        sa.UniqueConstraint("pseudonym", name=op.f("uq_users_pseudonym")),
    )
    op.create_foreign_key(
        "organizations_approved_by_fk", "organizations", "users", ["approved_by"], ["id"]
    )

    op.create_table(
        "refresh_tokens",
        uuid_pk(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.Text(), nullable=False),
        tz("expires_at", nullable=False),
        tz("revoked_at"),
        created_at(),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_refresh_tokens_user_id_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_refresh_tokens")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_refresh_tokens_token_hash")),
    )

    op.create_table(
        "devices",
        uuid_pk(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        jsonb("public_key_jwk", nullable=False),
        sa.Column("key_fingerprint", sa.Text(), nullable=False),
        tz("registered_at", nullable=False, default_now=True),
        tz("revoked_at"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_devices_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_devices")),
        sa.UniqueConstraint("key_fingerprint", name=op.f("uq_devices_key_fingerprint")),
    )
    op.create_index(
        "devices_one_active",
        "devices",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )

    # ---- geography and elections ---------------------------------------------
    op.create_table(
        "polling_units",
        sa.Column("pu_id", sa.Text(), nullable=False),
        sa.Column("zone", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("lga", sa.Text(), nullable=False),
        sa.Column("ward", sa.Text(), nullable=False),
        sa.Column("settlement", sa.Text(), nullable=False),
        sa.Column("registered_voters", sa.Integer(), nullable=False),
        sa.Column("network_coverage", sa.Text(), nullable=False),
        sa.Column("distance_to_lga_hq_km", sa.Numeric(precision=6, scale=1), nullable=True),
        sa.CheckConstraint("pu_id ~ '^SIM-[0-9]{5}$'", name=op.f("ck_polling_units_pu_id_format")),
        sa.CheckConstraint(
            "settlement IN ('urban','rural')", name=op.f("ck_polling_units_settlement_values")
        ),
        sa.CheckConstraint(
            "registered_voters >= 0",
            name=op.f("ck_polling_units_registered_voters_non_negative"),
        ),
        sa.CheckConstraint(
            "network_coverage IN ('none','2G','3G','4G')",
            name=op.f("ck_polling_units_network_coverage_values"),
        ),
        sa.PrimaryKeyConstraint("pu_id", name=op.f("pk_polling_units")),
    )
    op.create_index("polling_units_ward_idx", "polling_units", ["state", "lga", "ward"])

    op.create_table(
        "elections",
        uuid_pk(),
        sa.Column("name", sa.Text(), nullable=False),
        tz("polls_open_at", nullable=False),
        tz("polls_close_at", nullable=False),
        tz("roster_freeze_at", nullable=False),
        sa.Column(
            "auto_reveal_after",
            sa.Interval(),
            server_default=sa.text("interval '24 hours'"),
            nullable=False,
        ),
        created_at(),
        sa.CheckConstraint(
            "roster_freeze_at < polls_open_at AND polls_open_at < polls_close_at",
            name=op.f("ck_elections_time_order"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_elections")),
    )

    # ---- invites and assignments ---------------------------------------------
    op.create_table(
        "invites",
        uuid_pk(),
        sa.Column("election_id", sa.Uuid(), nullable=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("role", enum("user_role"), server_default=sa.text("'OFFICER'"), nullable=False),
        sa.Column("invitee_name", sa.Text(), nullable=False),
        sa.Column("invitee_email", sa.Text(), nullable=True),
        sa.Column("invitee_phone", sa.Text(), nullable=True),
        sa.Column("pu_id", sa.Text(), nullable=True),
        sa.Column("code_hash", sa.Text(), nullable=True),
        sa.Column(
            "status", enum("invite_status"), server_default=sa.text("'PROPOSED'"), nullable=False
        ),
        sa.Column("proposed_by", sa.Uuid(), nullable=False),
        sa.Column("approved_by", sa.Uuid(), nullable=True),
        tz("approved_at"),
        sa.Column("is_post_freeze", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        tz("expires_at", nullable=False),
        sa.Column("accepted_user", sa.Uuid(), nullable=True),
        tz("accepted_at"),
        created_at(),
        sa.CheckConstraint("role IN ('ORG_ADMIN','OFFICER')", name=op.f("ck_invites_role_values")),
        sa.CheckConstraint(
            "invitee_email IS NOT NULL OR invitee_phone IS NOT NULL",
            name=op.f("ck_invites_contact"),
        ),
        sa.CheckConstraint(
            "role = 'ORG_ADMIN' OR (pu_id IS NOT NULL AND election_id IS NOT NULL)",
            name=op.f("ck_invites_officer_has_unit"),
        ),
        sa.CheckConstraint(
            "approved_by IS NULL OR approved_by <> proposed_by",
            name=op.f("ck_invites_different_approver"),
        ),
        sa.CheckConstraint(
            "status IN ('PROPOSED','REVOKED','EXPIRED') OR code_hash IS NOT NULL",
            name=op.f("ck_invites_code_after_approval"),
        ),
        sa.CheckConstraint(
            "NOT is_post_freeze OR (reason IS NOT NULL AND length(trim(reason)) >= 10)",
            name=op.f("ck_invites_post_freeze_reason"),
        ),
        sa.ForeignKeyConstraint(
            ["election_id"], ["elections.id"], name=op.f("fk_invites_election_id_elections")
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_invites_org_id_organizations")
        ),
        sa.ForeignKeyConstraint(
            ["pu_id"], ["polling_units.pu_id"], name=op.f("fk_invites_pu_id_polling_units")
        ),
        sa.ForeignKeyConstraint(
            ["proposed_by"], ["users.id"], name=op.f("fk_invites_proposed_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["approved_by"], ["users.id"], name=op.f("fk_invites_approved_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["accepted_user"], ["users.id"], name=op.f("fk_invites_accepted_user_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invites")),
        sa.UniqueConstraint("code_hash", name=op.f("uq_invites_code_hash")),
    )

    op.create_table(
        "assignments",
        uuid_pk(),
        sa.Column("election_id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("pu_id", sa.Text(), nullable=False),
        sa.Column("invite_id", sa.Uuid(), nullable=False),
        sa.Column("is_post_freeze", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        tz("assigned_at", nullable=False, default_now=True),
        tz("revoked_at"),
        sa.ForeignKeyConstraint(
            ["election_id"], ["elections.id"], name=op.f("fk_assignments_election_id_elections")
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_assignments_org_id_organizations")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_assignments_user_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["pu_id"], ["polling_units.pu_id"], name=op.f("fk_assignments_pu_id_polling_units")
        ),
        sa.ForeignKeyConstraint(
            ["invite_id"], ["invites.id"], name=op.f("fk_assignments_invite_id_invites")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assignments")),
    )
    op.create_index(
        "assignments_one_active",
        "assignments",
        ["election_id", "org_id", "pu_id"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )

    # ---- uploads, typed totals and extraction ---------------------------------
    op.create_table(
        "uploads",
        uuid_pk(),
        sa.Column("election_id", sa.Uuid(), nullable=False),
        sa.Column("assignment_id", sa.Uuid(), nullable=True),
        sa.Column("pu_id", sa.Text(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("source", enum("source_role"), nullable=False),
        sa.Column("uploader_id", sa.Uuid(), nullable=True),
        sa.Column("device_id", sa.Uuid(), nullable=True),
        sa.Column("client_capture_id", sa.Uuid(), nullable=False),
        sa.Column("image_path", sa.Text(), nullable=False),
        sa.Column("image_content_type", sa.Text(), nullable=False),
        sa.Column("image_sha256", sa.CHAR(length=64), nullable=False),
        sa.Column("image_phash", sa.CHAR(length=16), nullable=False),
        jsonb("capture_record", nullable=True),
        sa.Column("device_signature", sa.Text(), nullable=True),
        tz("device_time"),
        tz("server_received_at", nullable=False, default_now=True),
        sa.Column("typed_pu_code", sa.Text(), nullable=True),
        sa.Column("typed_accredited", sa.Integer(), nullable=True),
        sa.Column("typed_total_valid", sa.Integer(), nullable=True),
        sa.Column("typed_rejected", sa.Integer(), nullable=True),
        sa.Column("typed_total_cast", sa.Integer(), nullable=True),
        sa.Column("is_late", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "status", enum("upload_status"), server_default=sa.text("'QUEUED'"), nullable=False
        ),
        sa.Column("ledger_seq", sa.BigInteger(), nullable=True),
        jsonb("receipt", nullable=True),
        sa.Column("receipt_signature", sa.Text(), nullable=True),
        created_at(),
        sa.CheckConstraint(
            "image_content_type IN ('image/jpeg','image/png')",
            name=op.f("ck_uploads_image_content_type_values"),
        ),
        sa.CheckConstraint(
            "typed_accredited >= 0", name=op.f("ck_uploads_typed_accredited_non_negative")
        ),
        sa.CheckConstraint(
            "typed_total_valid >= 0", name=op.f("ck_uploads_typed_total_valid_non_negative")
        ),
        sa.CheckConstraint(
            "typed_rejected >= 0", name=op.f("ck_uploads_typed_rejected_non_negative")
        ),
        sa.CheckConstraint(
            "typed_total_cast >= 0", name=op.f("ck_uploads_typed_total_cast_non_negative")
        ),
        sa.CheckConstraint(
            "source = 'IREV_MOCK' OR (assignment_id IS NOT NULL AND uploader_id IS NOT NULL"
            " AND device_id IS NOT NULL AND device_signature IS NOT NULL)",
            name=op.f("ck_uploads_officer_upload_complete"),
        ),
        sa.ForeignKeyConstraint(
            ["election_id"], ["elections.id"], name=op.f("fk_uploads_election_id_elections")
        ),
        sa.ForeignKeyConstraint(
            ["assignment_id"],
            ["assignments.id"],
            name=op.f("fk_uploads_assignment_id_assignments"),
        ),
        sa.ForeignKeyConstraint(
            ["pu_id"], ["polling_units.pu_id"], name=op.f("fk_uploads_pu_id_polling_units")
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_uploads_org_id_organizations")
        ),
        sa.ForeignKeyConstraint(
            ["uploader_id"], ["users.id"], name=op.f("fk_uploads_uploader_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["device_id"], ["devices.id"], name=op.f("fk_uploads_device_id_devices")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_uploads")),
    )
    op.create_index(
        "uploads_sha_unique", "uploads", ["election_id", "pu_id", "image_sha256"], unique=True
    )
    op.create_index(
        "uploads_capture_unique",
        "uploads",
        ["uploader_id", "client_capture_id"],
        unique=True,
        postgresql_where=sa.text("uploader_id IS NOT NULL"),
    )
    op.create_index("uploads_unit_idx", "uploads", ["election_id", "pu_id"])
    op.create_index("uploads_phash_idx", "uploads", ["image_phash"])

    op.create_table(
        "extractions",
        uuid_pk(),
        sa.Column("upload_id", sa.Uuid(), nullable=False),
        sa.Column("read_no", sa.SmallInteger(), nullable=False),
        sa.Column("model_name", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        jsonb("output", nullable=False),
        sa.Column("schema_valid", sa.Boolean(), nullable=False),
        created_at(),
        sa.CheckConstraint("read_no IN (1, 2)", name=op.f("ck_extractions_read_no_values")),
        sa.ForeignKeyConstraint(
            ["upload_id"], ["uploads.id"], name=op.f("fk_extractions_upload_id_uploads")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_extractions")),
        sa.UniqueConstraint(
            "upload_id", "read_no", name=op.f("uq_extractions_upload_id_read_no")
        ),
    )

    op.create_table(
        "upload_fields",
        sa.Column("upload_id", sa.Uuid(), nullable=False),
        sa.Column("field", sa.Text(), nullable=False),
        sa.Column("read1_value", sa.Integer(), nullable=True),
        sa.Column("read2_value", sa.Integer(), nullable=True),
        sa.Column("words_value", sa.Integer(), nullable=True),
        sa.Column("typed_value", sa.Integer(), nullable=True),
        sa.Column("final_value", sa.Integer(), nullable=True),
        sa.Column("confidence", sa.Text(), nullable=False),
        sa.Column("verified", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "confidence IN ('HIGH','LOW')", name=op.f("ck_upload_fields_confidence_values")
        ),
        sa.ForeignKeyConstraint(
            ["upload_id"], ["uploads.id"], name=op.f("fk_upload_fields_upload_id_uploads")
        ),
        sa.PrimaryKeyConstraint("upload_id", "field", name=op.f("pk_upload_fields")),
    )

    # ---- closure and reveal --------------------------------------------------
    op.create_table(
        "unit_closures",
        sa.Column("election_id", sa.Uuid(), nullable=False),
        sa.Column("pu_id", sa.Text(), nullable=False),
        sa.Column("closed_by", sa.Uuid(), nullable=True),
        tz("closed_at"),
        tz("revealed_at"),
        sa.Column("auto_revealed", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.ForeignKeyConstraint(
            ["election_id"], ["elections.id"], name=op.f("fk_unit_closures_election_id_elections")
        ),
        sa.ForeignKeyConstraint(
            ["pu_id"], ["polling_units.pu_id"], name=op.f("fk_unit_closures_pu_id_polling_units")
        ),
        sa.ForeignKeyConstraint(
            ["closed_by"], ["users.id"], name=op.f("fk_unit_closures_closed_by_users")
        ),
        sa.PrimaryKeyConstraint("election_id", "pu_id", name=op.f("pk_unit_closures")),
    )

    op.create_table(
        "closure_confirmations",
        sa.Column("election_id", sa.Uuid(), nullable=False),
        sa.Column("pu_id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("verdict", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        created_at(),
        sa.CheckConstraint(
            "verdict IN ('CONFIRM','DISPUTE')", name=op.f("ck_closure_confirmations_verdict_values")
        ),
        sa.ForeignKeyConstraint(
            ["election_id"],
            ["elections.id"],
            name=op.f("fk_closure_confirmations_election_id_elections"),
        ),
        sa.ForeignKeyConstraint(
            ["pu_id"],
            ["polling_units.pu_id"],
            name=op.f("fk_closure_confirmations_pu_id_polling_units"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_closure_confirmations_user_id_users")
        ),
        sa.PrimaryKeyConstraint(
            "election_id", "pu_id", "user_id", name=op.f("pk_closure_confirmations")
        ),
    )

    # ---- flags ---------------------------------------------------------------
    op.create_table(
        "flags",
        uuid_pk(),
        sa.Column("election_id", sa.Uuid(), nullable=False),
        sa.Column("pu_id", sa.Text(), nullable=False),
        sa.Column("upload_id", sa.Uuid(), nullable=True),
        sa.Column("check_code", sa.Text(), nullable=False),
        sa.Column("rule_version", sa.Text(), nullable=False),
        sa.Column("severity", enum("flag_severity"), nullable=False),
        sa.Column("status", enum("flag_status"), server_default=sa.text("'OPEN'"), nullable=False),
        jsonb("details", nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        jsonb("benign_causes", nullable=False),
        created_at(),
        sa.ForeignKeyConstraint(
            ["election_id"], ["elections.id"], name=op.f("fk_flags_election_id_elections")
        ),
        sa.ForeignKeyConstraint(
            ["pu_id"], ["polling_units.pu_id"], name=op.f("fk_flags_pu_id_polling_units")
        ),
        sa.ForeignKeyConstraint(
            ["upload_id"], ["uploads.id"], name=op.f("fk_flags_upload_id_uploads")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_flags")),
    )
    op.create_index("flags_unit_idx", "flags", ["election_id", "pu_id"])

    op.create_table(
        "flag_events",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("flag_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("from_status", enum("flag_status"), nullable=False),
        sa.Column("to_status", enum("flag_status"), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        created_at(),
        sa.CheckConstraint(
            "length(trim(reason)) >= 5", name=op.f("ck_flag_events_reason_length")
        ),
        sa.ForeignKeyConstraint(
            ["flag_id"], ["flags.id"], name=op.f("fk_flag_events_flag_id_flags")
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"], ["users.id"], name=op.f("fk_flag_events_actor_id_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_flag_events")),
    )

    # ---- background jobs -----------------------------------------------------
    op.create_table(
        "jobs",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        jsonb("payload", nullable=False),
        sa.Column("status", enum("job_status"), server_default=sa.text("'PENDING'"), nullable=False),
        sa.Column("attempts", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        tz("run_after", nullable=False, default_now=True),
        tz("locked_at"),
        sa.Column("last_error", sa.Text(), nullable=True),
        created_at(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_jobs")),
    )
    op.create_index(
        "jobs_ready_idx",
        "jobs",
        ["status", "run_after"],
        postgresql_where=sa.text("status = 'PENDING'"),
    )

    # ---- evidence ledger -----------------------------------------------------
    op.create_table(
        "ledger_entries",
        sa.Column("seq", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        jsonb("payload", nullable=False),
        sa.Column("payload_sha256", sa.CHAR(length=64), nullable=False),
        sa.Column("prev_hash", sa.CHAR(length=64), nullable=False),
        sa.Column("entry_hash", sa.CHAR(length=64), nullable=False),
        sa.Column("key_id", sa.Text(), nullable=False),
        sa.Column("server_sig", sa.Text(), nullable=False),
        created_at(),
        sa.PrimaryKeyConstraint("seq", name=op.f("pk_ledger_entries")),
        sa.UniqueConstraint("entry_hash", name=op.f("uq_ledger_entries_entry_hash")),
    )

    op.create_table(
        "merkle_roots",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("from_seq", sa.BigInteger(), nullable=False),
        sa.Column("to_seq", sa.BigInteger(), nullable=False),
        sa.Column("root", sa.CHAR(length=64), nullable=False),
        sa.Column("key_id", sa.Text(), nullable=False),
        sa.Column("server_sig", sa.Text(), nullable=False),
        tz("published_at", nullable=False, default_now=True),
        sa.CheckConstraint("from_seq <= to_seq", name=op.f("ck_merkle_roots_seq_order")),
        sa.ForeignKeyConstraint(
            ["from_seq"],
            ["ledger_entries.seq"],
            name=op.f("fk_merkle_roots_from_seq_ledger_entries"),
        ),
        sa.ForeignKeyConstraint(
            ["to_seq"], ["ledger_entries.seq"], name=op.f("fk_merkle_roots_to_seq_ledger_entries")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_merkle_roots")),
    )

    op.create_table(
        "merkle_anchors",
        sa.Column("merkle_root_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("anchor_url", sa.Text(), nullable=False),
        tz("anchored_at", nullable=False, default_now=True),
        sa.ForeignKeyConstraint(
            ["merkle_root_id"],
            ["merkle_roots.id"],
            name=op.f("fk_merkle_anchors_merkle_root_id_merkle_roots"),
        ),
        sa.PrimaryKeyConstraint("merkle_root_id", name=op.f("pk_merkle_anchors")),
    )

    # ---- evidence exports ----------------------------------------------------
    op.create_table(
        "exports",
        uuid_pk(),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("pu_ids", postgresql.ARRAY(sa.Text()), nullable=True),
        sa.Column(
            "status", enum("export_status"), server_default=sa.text("'PENDING'"), nullable=False
        ),
        sa.Column("file_path", sa.Text(), nullable=True),
        sa.Column("sha256", sa.CHAR(length=64), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        created_at(),
        tz("ready_at"),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_exports_org_id_organizations")
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["users.id"], name=op.f("fk_exports_requested_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_exports")),
    )

    # ---- rate limiting -------------------------------------------------------
    op.create_table(
        "rate_limit_counters",
        sa.Column("bucket", sa.Text(), nullable=False),
        tz("window_start", nullable=False),
        sa.Column("count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.PrimaryKeyConstraint("bucket", "window_start", name=op.f("pk_rate_limit_counters")),
    )

    # ---- append-only enforcement ---------------------------------------------
    op.execute(
        """
        CREATE FUNCTION forbid_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
        END $$;
        """
    )
    for trigger, events, table in APPEND_ONLY_TRIGGERS:
        op.execute(
            f"CREATE TRIGGER {trigger} BEFORE {events} ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION forbid_change()"
        )


def downgrade() -> None:
    for trigger, _, table in reversed(APPEND_ONLY_TRIGGERS):
        op.execute(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")
    op.execute("DROP FUNCTION IF EXISTS forbid_change()")

    op.drop_table("rate_limit_counters")
    op.drop_table("exports")
    op.drop_table("merkle_anchors")
    op.drop_table("merkle_roots")
    op.drop_table("ledger_entries")
    op.drop_index("jobs_ready_idx", table_name="jobs")
    op.drop_table("jobs")
    op.drop_table("flag_events")
    op.drop_index("flags_unit_idx", table_name="flags")
    op.drop_table("flags")
    op.drop_table("closure_confirmations")
    op.drop_table("unit_closures")
    op.drop_table("upload_fields")
    op.drop_table("extractions")
    op.drop_index("uploads_phash_idx", table_name="uploads")
    op.drop_index("uploads_unit_idx", table_name="uploads")
    op.drop_index("uploads_capture_unique", table_name="uploads")
    op.drop_index("uploads_sha_unique", table_name="uploads")
    op.drop_table("uploads")
    op.drop_index("assignments_one_active", table_name="assignments")
    op.drop_table("assignments")
    op.drop_table("invites")
    op.drop_table("elections")
    op.drop_index("polling_units_ward_idx", table_name="polling_units")
    op.drop_table("polling_units")
    op.drop_index("devices_one_active", table_name="devices")
    op.drop_table("devices")
    op.drop_table("refresh_tokens")
    op.drop_constraint("organizations_approved_by_fk", "organizations", type_="foreignkey")
    op.drop_table("users")
    op.drop_index("organizations_party_label_unique", table_name="organizations")
    op.drop_table("organizations")

    for name in reversed(ENUMS):
        op.execute(f"DROP TYPE IF EXISTS {name}")
    op.execute("DROP EXTENSION IF EXISTS pgcrypto")
