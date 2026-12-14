"""Independent account sessions and login cooldown."""
from alembic import op
import sqlalchemy as sa

revision = "20261214_accounts"
down_revision = "20261212_word_enabled"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("user_account", sa.Column("failed_attempts", sa.Integer, nullable=False, server_default="0"))
    op.add_column("user_account", sa.Column("blocked_until", sa.DateTime))
    op.create_table(
        "user_session",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("user_account.id"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("csrf_token", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime, nullable=False, index=True),
        sa.Column("seed_namespace", sa.String(32), index=True),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )


def downgrade():
    op.drop_table("user_session")
    op.drop_column("user_account", "blocked_until")
    op.drop_column("user_account", "failed_attempts")
