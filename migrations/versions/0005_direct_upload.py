"""direct upload

A document is declared before its file arrives (feature 1.9): it waits in status 'awaiting_upload'
with the size its owner declared and the time its upload link expires, until the upload is checked.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-26 16:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = ("uploaded", "scanning", "parsing", "indexing", "ready", "failed")
NEW = ("awaiting_upload", *OLD)


def _in(values: tuple[str, ...]) -> str:
    return "status in (" + ", ".join(f"'{v}'" for v in values) + ")"


def upgrade() -> None:
    op.drop_constraint(op.f("ck_documents_status"), "documents", type_="check")
    op.create_check_constraint(op.f("ck_documents_status"), "documents", _in(NEW))
    op.add_column("documents", sa.Column("size_bytes", sa.BigInteger(), nullable=True))
    op.add_column("documents", sa.Column("upload_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(op.f("ck_documents_size_bytes"), "documents", "size_bytes is null or size_bytes > 0")


def downgrade() -> None:
    op.execute("delete from documents where status = 'awaiting_upload'")
    op.drop_constraint(op.f("ck_documents_size_bytes"), "documents", type_="check")
    op.drop_column("documents", "upload_expires_at")
    op.drop_column("documents", "size_bytes")
    op.drop_constraint(op.f("ck_documents_status"), "documents", type_="check")
    op.create_check_constraint(op.f("ck_documents_status"), "documents", _in(OLD))
