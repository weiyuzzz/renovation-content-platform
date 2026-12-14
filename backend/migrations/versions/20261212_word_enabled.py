"""Allow terms to be disabled within an immutable ruleset.

Revision ID: 20261212_word_enabled
Revises: 20261212_material_multipart
"""

from alembic import op
import sqlalchemy as sa

revision = "20261212_word_enabled"
down_revision = "20261212_material_multipart"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("forbidden_word", sa.Column(
        "enabled", sa.Boolean(), nullable=False, server_default=sa.true(),
    ))


def downgrade():
    op.drop_column("forbidden_word", "enabled")
