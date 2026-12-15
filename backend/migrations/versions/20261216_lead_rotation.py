"""Offline lead key rotation and paginated touch history."""
from alembic import op
import sqlalchemy as sa

revision = "20261216_lead_rotation"
down_revision = "20261215_growth_ledger"


def upgrade():
    op.create_index("ix_touch_history", "lead_touch", ["lead_id", "day", "sequence"])
    op.create_table(
        "lead_key_rotation",
        sa.Column("generation", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("wrapped_index", sa.Text),
        sa.Column("profiles", sa.Integer, nullable=False),
        sa.Column("followups", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now(), nullable=False),
    )


def downgrade():
    if op.get_context().as_sql or op.get_bind().scalar(sa.text("SELECT COUNT(*) FROM lead_key_rotation")):
        raise RuntimeError("请使用轮换前的备份和匹配密钥回退，不能丢弃查重索引密钥。")
    op.drop_table("lead_key_rotation")
    op.drop_index("ix_touch_history", table_name="lead_touch")
