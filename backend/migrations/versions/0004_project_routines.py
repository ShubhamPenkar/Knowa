"""weekly routine: linked customer sheet, customer worth, briefing

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('project_routines',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('organization_id', sa.String(length=36), nullable=False),
    sa.Column('project_id', sa.String(length=36), nullable=False),
    sa.Column('source_url', sa.Text(), nullable=True),
    sa.Column('id_column', sa.String(length=100), nullable=True),
    sa.Column('value_column', sa.String(length=100), nullable=True),
    sa.Column('capacity', sa.Integer(), nullable=True),
    sa.Column('holdout_fraction', sa.Float(), nullable=False),
    sa.Column('outcome_window_days', sa.Integer(), nullable=False),
    sa.Column('weekly_email', sa.Boolean(), nullable=False),
    sa.Column('customer_worth', sa.Float(), nullable=True),
    sa.Column('currency', sa.String(length=3), nullable=True),
    sa.Column('last_synced_at', sa.DateTime(), nullable=True),
    sa.Column('last_briefed_at', sa.DateTime(), nullable=True),
    sa.Column('last_result', sa.JSON(), nullable=True),
    sa.Column('last_error', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('project_id')
    )
    op.create_index('ix_project_routines_organization_id', 'project_routines', ['organization_id'])


def downgrade() -> None:
    op.drop_index('ix_project_routines_organization_id', table_name='project_routines')
    op.drop_table('project_routines')
