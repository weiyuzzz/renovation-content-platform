"""Keep compliance scan results and the word set used for each submission.

Revision ID: 20261210_script_compliance
Revises: 20261210_workspace
"""
from alembic import op
import sqlalchemy as sa

revision = "20261210_script_compliance"
down_revision = "20261210_workspace"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "script_compliance_check",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("script_id", sa.String(36), sa.ForeignKey("script.id"), nullable=False),
        sa.Column("version_id", sa.String(36), sa.ForeignKey("script_version.id"), nullable=True),
        sa.Column("word_set_id", sa.String(36), sa.ForeignKey("word_set.id"), nullable=False),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("user_account.id"), nullable=False),
        sa.Column("draft_revision", sa.Integer(), nullable=False),
        sa.Column("scope", sa.String(16), nullable=False),
        sa.Column("purpose", sa.String(16), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("medium_reason", sa.Text()),
        sa.Column("matches", sa.JSON(), nullable=False),
        sa.Column("seed_namespace", sa.String(32)),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_script_compliance_check_seed_namespace", "script_compliance_check", ["seed_namespace"])
    op.create_index("ix_script_compliance_check_script_id", "script_compliance_check", ["script_id"])


def downgrade() -> None:
    op.drop_table("script_compliance_check")
