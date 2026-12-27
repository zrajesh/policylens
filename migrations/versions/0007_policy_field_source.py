"""policy field source

A summary-card field (feature 1.13) keeps the section it was read from and the sentence it quotes, next
to its page and clause, so the card can show and link its source.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-27 11:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("policy_fields", sa.Column("section", sa.Text(), nullable=True))
    op.add_column("policy_fields", sa.Column("quote", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("policy_fields", "quote")
    op.drop_column("policy_fields", "section")
