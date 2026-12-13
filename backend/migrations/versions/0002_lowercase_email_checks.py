"""Lowercase email checks (schema v1.3).

users.email and invites.invitee_email must be stored lowercase, so the exact-match login lookup
on the normalised identifier cannot miss a mixed-case row.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-13
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_check_constraint(
        op.f("ck_users_email_lowercase"), "users", "email = lower(email)"
    )
    op.create_check_constraint(
        op.f("ck_invites_invitee_email_lowercase"),
        "invites",
        "invitee_email = lower(invitee_email)",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_invites_invitee_email_lowercase"), "invites", type_="check")
    op.drop_constraint(op.f("ck_users_email_lowercase"), "users", type_="check")
