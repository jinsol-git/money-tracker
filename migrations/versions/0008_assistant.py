"""Add the assistant connection, threads and records.

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assistant_connection",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("token_hash", sa.Text()),
        sa.Column("owner_sub", sa.Text()),
        sa.Column("scopes", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("share_page", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("connected_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("id = 1", name="ck_assistant_connection_single"),
    )
    op.create_table(
        "assistant_thread",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_table(
        "assistant_entry",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("thread_id", sa.BigInteger(), sa.ForeignKey("assistant_thread.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("title", sa.Text()),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("dedupe_key", sa.Text(), unique=True),
        sa.Column("details", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("shared_at", sa.DateTime(timezone=True)),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("kind IN ('report','owner_note','reply','question','suggestion')", name="ck_assistant_entry_kind"),
        sa.CheckConstraint("char_length(body) BETWEEN 1 AND 3000", name="ck_assistant_entry_body"),
    )
    op.create_index("ix_assistant_entry_thread_created", "assistant_entry", ["thread_id", "created_at", "id"])
    op.create_index("ix_assistant_entry_kind_created", "assistant_entry", ["kind", "created_at"])
    op.execute("INSERT INTO assistant_connection (id) VALUES (1)")
    op.execute("INSERT INTO assistant_thread (title) VALUES ('비서 기록')")


def downgrade() -> None:
    op.drop_table("assistant_entry")
    op.drop_table("assistant_thread")
    op.drop_table("assistant_connection")
