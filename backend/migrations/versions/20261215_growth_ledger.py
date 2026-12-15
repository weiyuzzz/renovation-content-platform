"""Growth rehearsal: trace spend and follow-ups without fabricating legacy history."""
from alembic import op
import sqlalchemy as sa

revision = "20261215_growth_ledger"
down_revision = "20261215_leads"


def log_table(name, *columns):
    op.create_table(
        name, sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("user_account.id"), nullable=False),
        *columns, sa.Column("seed_namespace", sa.String(32), index=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now(), nullable=False),
    )


def reference(table, column, target):
    op.add_column(table, sa.Column(column, sa.String(36), sa.ForeignKey(target, name=f"fk_{table}_{column}")),
                  inline_references=op.get_context().dialect.name == "sqlite")


def downgrade_reference(table, column, index):
    if op.get_context().dialect.name != "sqlite":
        op.drop_constraint(f"fk_{table}_{column}", table, type_="foreignkey")
    op.drop_index(index, table_name=table)
    op.drop_column(table, column)


def upgrade():
    op.add_column("ad_campaign", sa.Column("revision", sa.Integer, nullable=False, server_default="1"))
    op.add_column("ad_campaign", sa.Column("status", sa.String(16), nullable=False, server_default="active"))
    log_table("spend_batch", sa.Column("file_hash", sa.String(64), nullable=False))
    reference("campaign_spend", "batch_id", "spend_batch.id")
    op.add_column("campaign_spend", sa.Column("row_no", sa.Integer))
    op.create_index("uq_spend_batch_row", "campaign_spend", ["batch_id", "row_no"], unique=True)
    reference("sales_lead", "assignee_id", "user_account.id")
    op.create_index("ix_lead_assignee", "sales_lead", ["assignee_id", "created_at", "id"])
    op.add_column("sales_lead", sa.Column("signed_revision", sa.Integer))
    op.execute("UPDATE sales_lead SET signed_revision = revision WHERE signed_on IS NOT NULL")
    log_table("lead_follow",
              sa.Column("lead_id", sa.String(36), sa.ForeignKey("sales_lead.id"), nullable=False),
              sa.Column("revision", sa.Integer, nullable=False),
              sa.Column("details", sa.Text, nullable=False),
              sa.UniqueConstraint("lead_id", "revision"))


def downgrade():
    op.drop_table("lead_follow")
    op.drop_column("sales_lead", "signed_revision")
    downgrade_reference("sales_lead", "assignee_id", "ix_lead_assignee")
    downgrade_reference("campaign_spend", "batch_id", "uq_spend_batch_row")
    op.drop_column("campaign_spend", "row_no")
    op.drop_table("spend_batch")
    op.drop_column("ad_campaign", "status")
    op.drop_column("ad_campaign", "revision")
