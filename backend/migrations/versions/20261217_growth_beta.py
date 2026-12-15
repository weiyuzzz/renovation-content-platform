"""Indexed lead reminders and append-only spend corrections for V2 Beta 1."""
from alembic import op
import sqlalchemy as sa

revision = "20261217_growth_beta"
down_revision = "20261216_lead_rotation"


def upgrade():
    op.add_column("sales_lead", sa.Column("due_at", sa.DateTime))
    op.add_column("sales_lead", sa.Column("reminder_pending", sa.Boolean, server_default=sa.false(), nullable=False))
    # No access to plaintext or encryption keys during schema migration.
    op.execute("UPDATE sales_lead SET reminder_pending = 1 WHERE revision > 1 AND stage NOT IN ('签约', '流失')")
    op.create_index("ix_lead_due", "sales_lead", ["due_at", "id"])
    op.create_table(
        "spend_correction", sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("spend_id", sa.String(36), sa.ForeignKey("campaign_spend.id"), nullable=False),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("user_account.id"), nullable=False),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("reason", sa.String(32), nullable=False),
        sa.Column("cost", sa.Numeric(14, 2), nullable=False),
        *(sa.Column(k, sa.Integer, nullable=False) for k in ("impressions", "clicks", "forms")),
        sa.Column("seed_namespace", sa.String(32), index=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("spend_id", "revision"),
    )


def downgrade():
    if op.get_context().as_sql or op.get_bind().scalar(sa.text("SELECT COUNT(*) FROM spend_correction")):
        raise RuntimeError("已有消耗更正或无法核对，请使用更正前完整备份回退。")
    op.drop_table("spend_correction")
    op.drop_index("ix_lead_due", table_name="sales_lead")
    op.drop_column("sales_lead", "reminder_pending")
    op.drop_column("sales_lead", "due_at")
