"""Organisation names unique case-insensitively (schema v1.4).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "organizations_name_lower_unique",
        "organizations",
        [sa.text("lower(name)")],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("organizations_name_lower_unique", table_name="organizations")
