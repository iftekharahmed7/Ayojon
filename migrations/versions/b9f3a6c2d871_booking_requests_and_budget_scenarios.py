"""booking requests and budget scenarios (Module 3, feature 4)

Revision ID: b9f3a6c2d871
Revises: a7d4c1e90f36
Create Date: 2026-12-08 15:00:00.000000

If the team adds another migration before this one is merged, change down_revision below to the
newest revision so there is only one head. Check with:  python -m flask db heads
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b9f3a6c2d871'
down_revision = 'a7d4c1e90f36'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('booking_requests',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('project_id', sa.Integer(), nullable=False),
    sa.Column('vendor_id', sa.Integer(), nullable=False),
    sa.Column('package_id', sa.Integer(), nullable=True),
    sa.Column('package_name', sa.String(length=120), server_default='', nullable=False),
    sa.Column('estimated_cost', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('service_date', sa.Date(), nullable=False),
    sa.Column('guest_count', sa.Integer(), nullable=False),
    sa.Column('message', sa.Text(), server_default='', nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('vendor_note', sa.Text(), server_default='', nullable=False),
    sa.Column('alternative_date', sa.Date(), nullable=True),
    sa.Column('decided_at', sa.DateTime(), nullable=True),
    sa.Column('completed_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['package_id'], ['packages.id'], name=op.f('fk_booking_requests_package_id_packages'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['project_id'], ['wedding_projects.id'], name=op.f('fk_booking_requests_project_id_wedding_projects'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['vendor_id'], ['vendor_profiles.id'], name=op.f('fk_booking_requests_vendor_id_vendor_profiles'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_booking_requests'))
    )
    with op.batch_alter_table('booking_requests', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_booking_requests_project_id'), ['project_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_booking_requests_vendor_id'), ['vendor_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_booking_requests_service_date'), ['service_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_booking_requests_status'), ['status'], unique=False)

    op.create_table('budget_scenarios',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('project_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('total_budget', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('status', sa.String(length=10), server_default='draft', nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('applied_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['project_id'], ['wedding_projects.id'], name=op.f('fk_budget_scenarios_project_id_wedding_projects'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_budget_scenarios'))
    )
    with op.batch_alter_table('budget_scenarios', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_budget_scenarios_project_id'), ['project_id'], unique=False)

    op.create_table('budget_scenario_items',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('scenario_id', sa.Integer(), nullable=False),
    sa.Column('category_id', sa.Integer(), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.ForeignKeyConstraint(['category_id'], ['service_categories.id'], name=op.f('fk_budget_scenario_items_category_id_service_categories'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['scenario_id'], ['budget_scenarios.id'], name=op.f('fk_budget_scenario_items_scenario_id_budget_scenarios'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_budget_scenario_items')),
    sa.UniqueConstraint('scenario_id', 'category_id', name=op.f('uq_budget_scenario_items_scenario_id'))
    )
    with op.batch_alter_table('budget_scenario_items', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_budget_scenario_items_scenario_id'), ['scenario_id'], unique=False)


def downgrade():
    with op.batch_alter_table('budget_scenario_items', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_budget_scenario_items_scenario_id'))
    op.drop_table('budget_scenario_items')

    with op.batch_alter_table('budget_scenarios', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_budget_scenarios_project_id'))
    op.drop_table('budget_scenarios')

    with op.batch_alter_table('booking_requests', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_booking_requests_status'))
        batch_op.drop_index(batch_op.f('ix_booking_requests_service_date'))
        batch_op.drop_index(batch_op.f('ix_booking_requests_vendor_id'))
        batch_op.drop_index(batch_op.f('ix_booking_requests_project_id'))
    op.drop_table('booking_requests')
