"""anonymous sessions

Each anonymous session owns one anonymous users row, so every per-user foreign key and ownership
trigger from 0001 protects its data as it would an account's.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-26 11:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("is_anonymous", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.alter_column("users", "email", existing_type=sa.Text(), nullable=True)
    op.create_check_constraint(op.f("ck_users_email_unless_anonymous"), "users", "is_anonymous or email is not null")
    # The sweep looks for anonymous users by age.
    op.create_index(
        "ix_users_anonymous_created_at",
        "users",
        ["created_at"],
        unique=False,
        postgresql_where=sa.text("is_anonymous"),
    )
    op.create_table(
        "anon_sessions",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("token_hash", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("token_hash ~ '^[0-9a-f]{64}$'", name=op.f("ck_anon_sessions_token_hash_hex")),
        sa.CheckConstraint("expires_at > created_at", name=op.f("ck_anon_sessions_expires_after_created")),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_anon_sessions_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_anon_sessions")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_anon_sessions_token_hash")),
        sa.UniqueConstraint("user_id", name=op.f("uq_anon_sessions_user_id")),
    )
    op.create_index("ix_anon_sessions_expires_at", "anon_sessions", ["expires_at"], unique=False)
    # Same mechanisms as 0001: updated_at kept by the database, and the owner can never change.
    op.execute(
        "create trigger anon_sessions_set_updated_at before update on anon_sessions "
        "for each row execute function set_updated_at()"
    )
    op.execute(
        "create trigger anon_sessions_user_id_immutable before update of user_id on anon_sessions "
        "for each row execute function forbid_owner_change('user_id')"
    )


def downgrade() -> None:
    op.execute("drop trigger if exists anon_sessions_user_id_immutable on anon_sessions")
    op.execute("drop trigger if exists anon_sessions_set_updated_at on anon_sessions")
    op.drop_index("ix_anon_sessions_expires_at", table_name="anon_sessions")
    op.drop_table("anon_sessions")
    # Anonymous users have no email, which 0001 requires; their data goes with them (cascade).
    op.execute("delete from users where is_anonymous")
    op.drop_index("ix_users_anonymous_created_at", table_name="users", postgresql_where=sa.text("is_anonymous"))
    op.drop_constraint(op.f("ck_users_email_unless_anonymous"), "users", type_="check")
    op.alter_column("users", "email", existing_type=sa.Text(), nullable=False)
    op.drop_column("users", "is_anonymous")
