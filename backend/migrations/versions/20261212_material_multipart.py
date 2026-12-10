"""Persist multipart sessions and reversible archival.

Revision ID: 20261212_material_multipart
Revises: 20261211_material_tags
"""
from alembic import op
import sqlalchemy as sa

revision = "20261212_material_multipart"
down_revision = "20261211_material_tags"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("material", sa.Column("archived_at", sa.DateTime()))
    op.create_table(
        "material_upload",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("user_account.id"), nullable=False),
        sa.Column("ip_id", sa.String(36), sa.ForeignKey("ip_account.id"), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("mime", sa.String(100), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("hashes", sa.JSON(), nullable=False),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("multipart_id", sa.String(512), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("seed_namespace", sa.String(32)),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("actor_id", "ip_id", "kind", "fingerprint", name="uq_material_upload_fingerprint"),
    )
    op.create_index("ix_material_upload_seed_namespace", "material_upload", ["seed_namespace"])


def downgrade():
    op.drop_table("material_upload")
    op.drop_column("material", "archived_at")
