"""Schema before customer lists, holdouts and invitations.

A database created by an earlier version already has these tables:
run `alembic stamp 0001` once, then `alembic upgrade head`.

Revision ID: 0001
Revises: 
"""

import sqlalchemy as sa
from alembic import op


revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('organizations',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('slug', sa.String(length=50), nullable=False),
    sa.Column('industry', sa.String(length=50), nullable=True),
    sa.Column('plan', sa.String(length=20), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('organizations', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_organizations_slug'), ['slug'], unique=True)

    op.create_table('api_keys',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('organization_id', sa.String(length=36), nullable=False),
    sa.Column('key', sa.String(length=100), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('scopes', sa.JSON(), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('last_used', sa.DateTime(), nullable=True),
    sa.Column('expires_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('api_keys', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_api_keys_key'), ['key'], unique=True)
        batch_op.create_index(batch_op.f('ix_api_keys_organization_id'), ['organization_id'], unique=False)

    op.create_table('custom_actions',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('organization_id', sa.String(length=36), nullable=False),
    sa.Column('code', sa.String(length=50), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('estimated_cost', sa.Float(), nullable=False),
    sa.Column('estimated_impact', sa.Float(), nullable=False),
    sa.Column('applicable_when', sa.JSON(), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('custom_actions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_custom_actions_organization_id'), ['organization_id'], unique=False)

    op.create_table('datasets',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('organization_id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('file_path', sa.String(length=500), nullable=False),
    sa.Column('file_size', sa.Integer(), nullable=False),
    sa.Column('row_count', sa.Integer(), nullable=False),
    sa.Column('columns', sa.JSON(), nullable=False),
    sa.Column('uploaded_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('datasets', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_datasets_organization_id'), ['organization_id'], unique=False)

    op.create_table('users',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('organization_id', sa.String(length=36), nullable=False),
    sa.Column('email', sa.String(length=255), nullable=False),
    sa.Column('password_hash', sa.String(length=255), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('role', sa.String(length=20), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('last_login', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_users_email'), ['email'], unique=True)
        batch_op.create_index(batch_op.f('ix_users_organization_id'), ['organization_id'], unique=False)

    op.create_table('projects',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('organization_id', sa.String(length=36), nullable=False),
    sa.Column('dataset_id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('target_column', sa.String(length=100), nullable=False),
    sa.Column('target_positive_label', sa.String(length=100), nullable=False),
    sa.Column('target_description', sa.String(length=200), nullable=False),
    sa.Column('problem_type', sa.String(length=50), nullable=False),
    sa.Column('feature_columns', sa.JSON(), nullable=False),
    sa.Column('feature_config', sa.JSON(), nullable=True),
    sa.Column('model_type', sa.String(length=50), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['dataset_id'], ['datasets.id'], ),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('projects', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_projects_organization_id'), ['organization_id'], unique=False)

    op.create_table('project_predictions',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('project_id', sa.String(length=36), nullable=False),
    sa.Column('model_version', sa.String(length=50), nullable=False),
    sa.Column('entity_id', sa.String(length=100), nullable=True),
    sa.Column('features', sa.JSON(), nullable=False),
    sa.Column('probability', sa.Float(), nullable=True),
    sa.Column('confidence', sa.Float(), nullable=True),
    sa.Column('risk_level', sa.String(length=20), nullable=True),
    sa.Column('predicted_value', sa.Float(), nullable=True),
    sa.Column('shap_values', sa.JSON(), nullable=True),
    sa.Column('top_factors', sa.JSON(), nullable=True),
    sa.Column('recommendations', sa.JSON(), nullable=True),
    sa.Column('actual_outcome', sa.String(length=50), nullable=True),
    sa.Column('action_taken', sa.String(length=100), nullable=True),
    sa.Column('feedback_date', sa.DateTime(), nullable=True),
    sa.Column('low_confidence', sa.Boolean(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('project_predictions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_project_predictions_entity_id'), ['entity_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_project_predictions_project_id'), ['project_id'], unique=False)

    op.create_table('trained_models',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('project_id', sa.String(length=36), nullable=False),
    sa.Column('version', sa.String(length=50), nullable=False),
    sa.Column('model_path', sa.String(length=500), nullable=False),
    sa.Column('accuracy', sa.Float(), nullable=True),
    sa.Column('precision_score', sa.Float(), nullable=True),
    sa.Column('recall_score', sa.Float(), nullable=True),
    sa.Column('f1_score', sa.Float(), nullable=True),
    sa.Column('auc_roc', sa.Float(), nullable=True),
    sa.Column('mae', sa.Float(), nullable=True),
    sa.Column('mse', sa.Float(), nullable=True),
    sa.Column('rmse', sa.Float(), nullable=True),
    sa.Column('r2_score', sa.Float(), nullable=True),
    sa.Column('feature_importance', sa.JSON(), nullable=True),
    sa.Column('training_samples', sa.Integer(), nullable=False),
    sa.Column('training_time_seconds', sa.Float(), nullable=True),
    sa.Column('trained_at', sa.DateTime(), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('trained_models', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_trained_models_project_id'), ['project_id'], unique=False)

    op.create_table('decisions',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('organization_id', sa.String(length=36), nullable=False),
    sa.Column('project_id', sa.String(length=36), nullable=False),
    sa.Column('prediction_id', sa.String(length=36), nullable=True),
    sa.Column('entity_id', sa.String(length=100), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('action_code', sa.String(length=100), nullable=False),
    sa.Column('action_name', sa.String(length=200), nullable=False),
    sa.Column('action_description', sa.Text(), nullable=True),
    sa.Column('probability_at_commit', sa.Float(), nullable=True),
    sa.Column('risk_level_at_commit', sa.String(length=20), nullable=True),
    sa.Column('expected_probability_after', sa.Float(), nullable=True),
    sa.Column('expected_lift', sa.Float(), nullable=True),
    sa.Column('decision_summary', sa.Text(), nullable=True),
    sa.Column('case_snapshot', sa.JSON(), nullable=True),
    sa.Column('recheck_interval_days', sa.Integer(), nullable=False),
    sa.Column('recheck_at', sa.DateTime(), nullable=True),
    sa.Column('last_checkin_at', sa.DateTime(), nullable=True),
    sa.Column('checkin_count', sa.Integer(), nullable=False),
    sa.Column('actual_outcome', sa.String(length=50), nullable=True),
    sa.Column('outcome_notes', sa.Text(), nullable=True),
    sa.Column('autopsy_narrative', sa.Text(), nullable=True),
    sa.Column('assignee_user_id', sa.String(length=36), nullable=True),
    sa.Column('committed_by_user_id', sa.String(length=36), nullable=True),
    sa.Column('committed_at', sa.DateTime(), nullable=False),
    sa.Column('closed_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['assignee_user_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['committed_by_user_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['prediction_id'], ['project_predictions.id'], ),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('decisions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_decisions_assignee_user_id'), ['assignee_user_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_decisions_committed_by_user_id'), ['committed_by_user_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_decisions_entity_id'), ['entity_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_decisions_organization_id'), ['organization_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_decisions_prediction_id'), ['prediction_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_decisions_project_id'), ['project_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_decisions_recheck_at'), ['recheck_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_decisions_status'), ['status'], unique=False)

    op.create_table('decision_activities',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('organization_id', sa.String(length=36), nullable=False),
    sa.Column('decision_id', sa.String(length=36), nullable=False),
    sa.Column('actor_user_id', sa.String(length=36), nullable=True),
    sa.Column('event', sa.String(length=40), nullable=False),
    sa.Column('payload', sa.JSON(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['actor_user_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['decision_id'], ['decisions.id'], ),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('decision_activities', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_decision_activities_actor_user_id'), ['actor_user_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_decision_activities_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_decision_activities_decision_id'), ['decision_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_decision_activities_event'), ['event'], unique=False)
        batch_op.create_index(batch_op.f('ix_decision_activities_organization_id'), ['organization_id'], unique=False)



def downgrade() -> None:
    with op.batch_alter_table('decision_activities', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_decision_activities_organization_id'))
        batch_op.drop_index(batch_op.f('ix_decision_activities_event'))
        batch_op.drop_index(batch_op.f('ix_decision_activities_decision_id'))
        batch_op.drop_index(batch_op.f('ix_decision_activities_created_at'))
        batch_op.drop_index(batch_op.f('ix_decision_activities_actor_user_id'))

    op.drop_table('decision_activities')
    with op.batch_alter_table('decisions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_decisions_status'))
        batch_op.drop_index(batch_op.f('ix_decisions_recheck_at'))
        batch_op.drop_index(batch_op.f('ix_decisions_project_id'))
        batch_op.drop_index(batch_op.f('ix_decisions_prediction_id'))
        batch_op.drop_index(batch_op.f('ix_decisions_organization_id'))
        batch_op.drop_index(batch_op.f('ix_decisions_entity_id'))
        batch_op.drop_index(batch_op.f('ix_decisions_committed_by_user_id'))
        batch_op.drop_index(batch_op.f('ix_decisions_assignee_user_id'))

    op.drop_table('decisions')
    with op.batch_alter_table('trained_models', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_trained_models_project_id'))

    op.drop_table('trained_models')
    with op.batch_alter_table('project_predictions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_project_predictions_project_id'))
        batch_op.drop_index(batch_op.f('ix_project_predictions_entity_id'))

    op.drop_table('project_predictions')
    with op.batch_alter_table('projects', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_projects_organization_id'))

    op.drop_table('projects')
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_users_organization_id'))
        batch_op.drop_index(batch_op.f('ix_users_email'))

    op.drop_table('users')
    with op.batch_alter_table('datasets', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_datasets_organization_id'))

    op.drop_table('datasets')
    with op.batch_alter_table('custom_actions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_custom_actions_organization_id'))

    op.drop_table('custom_actions')
    with op.batch_alter_table('api_keys', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_api_keys_organization_id'))
        batch_op.drop_index(batch_op.f('ix_api_keys_key'))

    op.drop_table('api_keys')
    with op.batch_alter_table('organizations', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_organizations_slug'))

    op.drop_table('organizations')
