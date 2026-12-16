"""Store opt-in model grants and simulated usage, never prompt or response bodies."""
from alembic import op
import sqlalchemy as sa

revision = "20261218_model_usage"
down_revision = "20261217_growth_beta"


def common():
    return (sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("seed_namespace", sa.String(32), index=True),
            sa.Column("created_at", sa.DateTime, server_default=sa.func.now(), nullable=False))


def parent(name, table, nullable=False):
    return sa.Column(name, sa.String(36), sa.ForeignKey(table + ".id"), nullable=nullable)


def upgrade():
    op.create_table("model_policy", *common(), parent("user_id", "user_account"), parent("ip_id", "ip_account"),
                    sa.Column("enabled", sa.Boolean, nullable=False),
                    *(sa.Column(k, sa.Integer, nullable=False) for k in ("daily_calls", "budget_fen", "revision")),
                    sa.UniqueConstraint("user_id", "ip_id"))
    op.create_table("model_call", *common(), parent("policy_id", "model_policy"), parent("topic_id", "topic"),
                    parent("script_id", "script", True), sa.Column("day", sa.Date, nullable=False),
                    sa.Column("adapter", sa.String(32), nullable=False), sa.Column("state", sa.String(24), nullable=False),
                    sa.Column("cost_fen", sa.Integer, nullable=False), sa.Column("input_tokens", sa.Integer),
                    sa.Column("output_tokens", sa.Integer), sa.Column("reason", sa.String(32)))
    op.create_index("ix_model_policy_day", "model_call", ["policy_id", "day"])


def downgrade():
    if op.get_context().as_sql or op.get_bind().scalar(sa.text("SELECT COUNT(*) FROM model_policy")):
        raise RuntimeError("模型授权或用量可能丢失，请从升级前备份恢复。")
    op.drop_table("model_call")
    op.drop_table("model_policy")
