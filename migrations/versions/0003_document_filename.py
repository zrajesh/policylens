"""document file name

The display name of an uploaded file lives with its document row, so background jobs carry only ids.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-26 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("filename", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_documents_filename_length"), "documents", "filename is null or length(filename) between 1 and 255"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_documents_filename_length"), "documents", type_="check")
    op.drop_column("documents", "filename")
