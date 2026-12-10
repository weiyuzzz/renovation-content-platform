"""Persist development workspace sessions.

Revision ID: 20261210_workspace
Revises: 20261210_p0_data
"""
from alembic import op
import sqlalchemy as sa

revision = "20261210_workspace"
down_revision = "20261210_p0_data"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mock_workspace_session",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("user_account.id"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("csrf_token", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("seed_namespace", sa.String(32)),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_mock_workspace_session_seed_namespace", "mock_workspace_session", ["seed_namespace"])
    op.create_index("ix_mock_workspace_session_expires_at", "mock_workspace_session", ["expires_at"])


def downgrade() -> None:
    op.drop_table("mock_workspace_session")
