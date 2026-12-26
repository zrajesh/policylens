"""policy name

A policy has a name its owner can change (feature 1.8). An upload names it after the file.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-26 15:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("policies", sa.Column("name", sa.Text(), nullable=False, server_default=sa.text("'Untitled policy'")))
    op.create_check_constraint(op.f("ck_policies_name_length"), "policies", "length(name) between 1 and 120")
    # Keyset pagination walks (created_at, id) newest first.
    op.drop_index("ix_policies_user_id_created_at", table_name="policies")
    op.create_index("ix_policies_user_id_created_at_id", "policies", ["user_id", "created_at", "id"])


def downgrade() -> None:
    op.drop_index("ix_policies_user_id_created_at_id", table_name="policies")
    op.create_index("ix_policies_user_id_created_at", "policies", ["user_id", "created_at"])
    op.drop_constraint(op.f("ck_policies_name_length"), "policies", type_="check")
    op.drop_column("policies", "name")
