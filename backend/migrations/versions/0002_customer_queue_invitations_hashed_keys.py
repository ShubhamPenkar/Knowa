"""customer queue, invitations, hashed keys

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

from app.database import hash_plaintext_api_keys


revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('invitations',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('organization_id', sa.String(length=36), nullable=False),
    sa.Column('email', sa.String(length=255), nullable=False),
    sa.Column('role', sa.String(length=20), nullable=False),
    sa.Column('token_hash', sa.String(length=100), nullable=False),
    sa.Column('invited_by_user_id', sa.String(length=36), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('expires_at', sa.DateTime(), nullable=False),
    sa.Column('accepted_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['invited_by_user_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('invitations', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_invitations_email'), ['email'], unique=False)
        batch_op.create_index(batch_op.f('ix_invitations_organization_id'), ['organization_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_invitations_token_hash'), ['token_hash'], unique=True)

    op.create_table('action_economics',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('organization_id', sa.String(length=36), nullable=False),
    sa.Column('project_id', sa.String(length=36), nullable=False),
    sa.Column('action_code', sa.String(length=100), nullable=False),
    sa.Column('unit_cost', sa.Float(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('project_id', 'action_code')
    )
    with op.batch_alter_table('action_economics', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_action_economics_organization_id'), ['organization_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_action_economics_project_id'), ['project_id'], unique=False)

    op.create_table('scoring_runs',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('organization_id', sa.String(length=36), nullable=False),
    sa.Column('project_id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(length=150), nullable=False),
    sa.Column('model_version', sa.String(length=50), nullable=False),
    sa.Column('n_rows', sa.Integer(), nullable=False),
    sa.Column('n_scored', sa.Integer(), nullable=False),
    sa.Column('n_skipped', sa.Integer(), nullable=False),
    sa.Column('warnings', sa.JSON(), nullable=True),
    sa.Column('capacity', sa.Integer(), nullable=True),
    sa.Column('holdout_fraction', sa.Float(), nullable=False),
    sa.Column('outcome_window_days', sa.Integer(), nullable=False),
    sa.Column('seed', sa.Integer(), nullable=False),
    sa.Column('created_by_user_id', sa.String(length=36), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('scoring_runs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_scoring_runs_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_scoring_runs_organization_id'), ['organization_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_scoring_runs_project_id'), ['project_id'], unique=False)

    with op.batch_alter_table('api_keys', schema=None) as batch_op:
        batch_op.add_column(sa.Column('key_prefix', sa.String(length=16), nullable=True))

    with op.batch_alter_table('project_predictions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('scoring_run_id', sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column('customer_value', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('planned_action_code', sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column('expected_lift', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('expected_net_value', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('priority_rank', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('arm', sa.String(length=12), nullable=True))
        batch_op.add_column(sa.Column('newly_randomized', sa.Boolean(), nullable=True))
        batch_op.create_index(batch_op.f('ix_project_predictions_arm'), ['arm'], unique=False)
        batch_op.create_index(batch_op.f('ix_project_predictions_scoring_run_id'), ['scoring_run_id'], unique=False)
        batch_op.create_foreign_key('fk_predictions_scoring_run', 'scoring_runs', ['scoring_run_id'], ['id'])

    with op.batch_alter_table('projects', schema=None) as batch_op:
        batch_op.add_column(sa.Column('outcome_direction', sa.String(length=10), server_default='prevent', nullable=False))
        batch_op.add_column(sa.Column('time_column', sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column('value_column', sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column('allow_sensitive_features', sa.Boolean(), server_default=sa.false(), nullable=False))

    with op.batch_alter_table('trained_models', schema=None) as batch_op:
        batch_op.add_column(sa.Column('evaluation', sa.JSON(), nullable=True))

    if not op.get_context().as_sql:  # no rows to read when only printing SQL
        hash_plaintext_api_keys(op.get_bind())


def downgrade() -> None:
    with op.batch_alter_table('trained_models', schema=None) as batch_op:
        batch_op.drop_column('evaluation')

    with op.batch_alter_table('projects', schema=None) as batch_op:
        batch_op.drop_column('allow_sensitive_features')
        batch_op.drop_column('value_column')
        batch_op.drop_column('time_column')
        batch_op.drop_column('outcome_direction')

    with op.batch_alter_table('project_predictions', schema=None) as batch_op:
        batch_op.drop_constraint('fk_predictions_scoring_run', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_project_predictions_scoring_run_id'))
        batch_op.drop_index(batch_op.f('ix_project_predictions_arm'))
        batch_op.drop_column('newly_randomized')
        batch_op.drop_column('arm')
        batch_op.drop_column('priority_rank')
        batch_op.drop_column('expected_net_value')
        batch_op.drop_column('expected_lift')
        batch_op.drop_column('planned_action_code')
        batch_op.drop_column('customer_value')
        batch_op.drop_column('scoring_run_id')

    with op.batch_alter_table('api_keys', schema=None) as batch_op:
        batch_op.drop_column('key_prefix')

    with op.batch_alter_table('scoring_runs', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_scoring_runs_project_id'))
        batch_op.drop_index(batch_op.f('ix_scoring_runs_organization_id'))
        batch_op.drop_index(batch_op.f('ix_scoring_runs_created_at'))

    op.drop_table('scoring_runs')
    with op.batch_alter_table('action_economics', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_action_economics_project_id'))
        batch_op.drop_index(batch_op.f('ix_action_economics_organization_id'))

    op.drop_table('action_economics')
    with op.batch_alter_table('invitations', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_invitations_token_hash'))
        batch_op.drop_index(batch_op.f('ix_invitations_organization_id'))
        batch_op.drop_index(batch_op.f('ix_invitations_email'))

    op.drop_table('invitations')
