"""customer names on lists, and which sheet column holds them

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op


revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('project_predictions', sa.Column('entity_name', sa.String(length=200), nullable=True))
    op.add_column('project_routines', sa.Column('name_column', sa.String(length=210), nullable=True))


def downgrade() -> None:
    op.drop_column('project_routines', 'name_column')
    op.drop_column('project_predictions', 'entity_name')
