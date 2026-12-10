"""Persist tags for private materials.

Revision ID: 20261211_material_tags
Revises: 20261210_script_compliance
"""
from alembic import op
import sqlalchemy as sa

revision = "20261211_material_tags"
down_revision = "20261210_script_compliance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "material_tag_link",
        sa.Column("material_id", sa.String(36), sa.ForeignKey("material.id"), primary_key=True),
        sa.Column("label", sa.String(50), primary_key=True),
        sa.Column("seed_namespace", sa.String(32)),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_material_tag_link_seed_namespace", "material_tag_link", ["seed_namespace"])
    op.create_index("ix_material_tag_link_label", "material_tag_link", ["label"])


def downgrade() -> None:
    op.drop_table("material_tag_link")
