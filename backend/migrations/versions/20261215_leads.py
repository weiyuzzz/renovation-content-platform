"""Offline growth workspace."""
from alembic import op
import sqlalchemy as sa

revision = "20261215_leads"
down_revision = "20261215_campaign"


def upgrade():
    op.create_table('sales_lead',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('phone_digest', sa.String(length=64), nullable=False),
    sa.Column('details', sa.Text(), nullable=False),
    sa.Column('stage', sa.String(length=16), nullable=False),
    sa.Column('valid', sa.Boolean(), nullable=False),
    sa.Column('signed_on', sa.Date(), nullable=True),
    sa.Column('revision', sa.Integer(), nullable=False),
    sa.Column('seed_namespace', sa.String(length=32), nullable=True),
    sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('phone_digest')
    )
    op.create_index(op.f('ix_sales_lead_seed_namespace'), 'sales_lead', ['seed_namespace'], unique=False)
    op.create_index(op.f('ix_sales_lead_signed_on'), 'sales_lead', ['signed_on'], unique=False)
    op.create_index('ix_sales_lead_stage_created', 'sales_lead', ['stage', 'created_at', 'id'], unique=False)
    op.create_table('lead_touch',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('lead_id', sa.String(length=36), nullable=False),
    sa.Column('video_id', sa.String(length=36), nullable=False),
    sa.Column('campaign_id', sa.String(length=36), nullable=True),
    sa.Column('source', sa.String(length=16), nullable=False),
    sa.Column('sequence', sa.Integer(), nullable=False),
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('seed_namespace', sa.String(length=32), nullable=True),
    sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=False),
    sa.ForeignKeyConstraint(['campaign_id'], ['ad_campaign.id'], ),
    sa.ForeignKeyConstraint(['lead_id'], ['sales_lead.id'], ),
    sa.ForeignKeyConstraint(['video_id'], ['published_video.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('lead_id', 'sequence')
    )
    op.create_index(op.f('ix_lead_touch_day'), 'lead_touch', ['day'], unique=False)
    op.create_index(op.f('ix_lead_touch_seed_namespace'), 'lead_touch', ['seed_namespace'], unique=False)


def downgrade():
    op.drop_table("lead_touch")
    op.drop_table("sales_lead")
