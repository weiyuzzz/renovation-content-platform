"""Versioned creative settings and durable read-only checks."""
from alembic import op
import sqlalchemy as sa

revision = "20261219_studio"
down_revision = "20261218_model_usage"


def common():
    return (sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("seed_namespace", sa.String(32), index=True),
            sa.Column("created_at", sa.DateTime, server_default=sa.func.now(), nullable=False))


def parent(name, table):
    return sa.Column(name, sa.String(36), sa.ForeignKey(table + ".id"), nullable=False)


def upgrade():
    op.create_table("studio_revision", *common(), parent("ip_id", "ip_account"), parent("actor_id", "user_account"),
                    sa.Column("revision", sa.Integer, nullable=False), sa.Column("settings", sa.JSON, nullable=False),
                    sa.UniqueConstraint("ip_id", "revision"))
    op.create_table("preflight_task", *common(), parent("user_id", "user_account"),
                    sa.Column("session_id", sa.String(36), nullable=False),
                    sa.Column("provider", sa.String(16), nullable=False), sa.Column("mode", sa.String(16), nullable=False),
                    sa.Column("minutes", sa.Integer, nullable=False), sa.Column("due_at", sa.DateTime, nullable=False),
                    sa.Column("expires_at", sa.DateTime, nullable=False), sa.Column("paused", sa.Boolean, nullable=False),
                    sa.Column("result", sa.JSON), sa.Column("lease", sa.String(36)), sa.Column("lease_until", sa.DateTime),
                    sa.UniqueConstraint("user_id", "provider"))


def downgrade():
    if op.get_context().as_sql or any(op.get_bind().scalar(sa.text(f"SELECT COUNT(*) FROM {name}"))
                                      for name in ("studio_revision", "preflight_task")):
        raise RuntimeError("已有创作配置或预检任务，请从升级前备份恢复。")
    op.drop_table("preflight_task")
    op.drop_table("studio_revision")
