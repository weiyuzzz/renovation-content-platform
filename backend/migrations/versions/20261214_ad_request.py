"""Optional advertising handoff at publication."""
from alembic import op
import sqlalchemy as sa

revision = "20261214_ad_request"
down_revision = "20261214_accounts"


def upgrade():
    op.create_table(
        "advertising_request",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("video_id", sa.String(36), sa.ForeignKey("published_video.id"), nullable=False, unique=True),
        sa.Column("requested_by", sa.String(36), sa.ForeignKey("user_account.id"), nullable=False),
        sa.Column("seed_namespace", sa.String(32), index=True),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )


def downgrade():
    op.drop_table("advertising_request")
