"""Offline growth workspace."""
from alembic import op
import sqlalchemy as sa

revision = "20261215_campaign"
down_revision = "20261214_ad_request"


def upgrade():
    op.create_table('ad_campaign',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('video_id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('platform', sa.String(length=20), nullable=False),
    sa.Column('area', sa.String(length=100), nullable=False),
    sa.Column('budget', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('starts', sa.Date(), nullable=False),
    sa.Column('ends', sa.Date(), nullable=False),
    sa.Column('seed_namespace', sa.String(length=32), nullable=True),
    sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=False),
    sa.ForeignKeyConstraint(['video_id'], ['published_video.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('name')
    )
    op.create_index(op.f('ix_ad_campaign_seed_namespace'), 'ad_campaign', ['seed_namespace'], unique=False)
    op.create_table('campaign_spend',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('campaign_id', sa.String(length=36), nullable=False),
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('cost', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('impressions', sa.Integer(), nullable=False),
    sa.Column('clicks', sa.Integer(), nullable=False),
    sa.Column('forms', sa.Integer(), nullable=False),
    sa.Column('seed_namespace', sa.String(length=32), nullable=True),
    sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=False),
    sa.ForeignKeyConstraint(['campaign_id'], ['ad_campaign.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('campaign_id', 'day')
    )
    op.create_index(op.f('ix_campaign_spend_day'), 'campaign_spend', ['day'], unique=False)
    op.create_index(op.f('ix_campaign_spend_seed_namespace'), 'campaign_spend', ['seed_namespace'], unique=False)


def downgrade():
    op.drop_table("campaign_spend")
    op.drop_table("ad_campaign")
