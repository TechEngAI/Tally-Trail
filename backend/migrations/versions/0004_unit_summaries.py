"""unit_summaries table and the ledger pu_id index (schema v1.5).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "unit_summaries",
        sa.Column("election_id", sa.Uuid(), nullable=False),
        sa.Column("pu_id", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("witness_count", sa.SmallInteger(), nullable=False),
        sa.Column("agreeing_roles", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("flag_count", sa.Integer(), nullable=False),
        sa.Column(
            "computed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('CONSISTENT_OBSERVED','CONSISTENT_NOT_OBSERVED','DISCREPANCY',"
            "'SINGLE_SOURCE')",
            name=op.f("ck_unit_summaries_status_values"),
        ),
        sa.CheckConstraint(
            "witness_count BETWEEN 0 AND 3", name=op.f("ck_unit_summaries_witness_count_range")
        ),
        sa.CheckConstraint(
            "flag_count >= 0", name=op.f("ck_unit_summaries_flag_count_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["election_id"],
            ["elections.id"],
            name=op.f("fk_unit_summaries_election_id_elections"),
        ),
        sa.ForeignKeyConstraint(
            ["pu_id"],
            ["polling_units.pu_id"],
            name=op.f("fk_unit_summaries_pu_id_polling_units"),
        ),
        sa.PrimaryKeyConstraint("election_id", "pu_id", name=op.f("pk_unit_summaries")),
    )
    op.create_index(
        "ledger_entries_pu_idx", "ledger_entries", [sa.text("(payload->>'pu_id')")]
    )


def downgrade() -> None:
    op.drop_index("ledger_entries_pu_idx", table_name="ledger_entries")
    op.drop_table("unit_summaries")
