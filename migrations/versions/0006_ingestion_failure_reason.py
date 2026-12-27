"""ingestion failure reason

A document that failed ingestion (feature 1.10) keeps why, as a code next to the message its owner
sees: unsafe (flagged by the malware scan, never read again), parse_failed, unreadable or index_failed
(all of which Retry may read again). Uploads turned down before ingestion have no reason.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-27 10:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REASONS = ("unsafe", "parse_failed", "unreadable", "index_failed")


def upgrade() -> None:
    op.add_column("documents", sa.Column("error_reason", sa.String(32), nullable=True))
    op.create_check_constraint(
        op.f("ck_documents_error_reason"),
        "documents",
        "error_reason is null or error_reason in (" + ", ".join(f"'{r}'" for r in REASONS) + ")",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_documents_error_reason"), "documents", type_="check")
    op.drop_column("documents", "error_reason")
