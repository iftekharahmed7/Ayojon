"""vendor rating, package exclusions and extra charges

Revision ID: a7d4c1e90f36
Revises: d5b2e8f31c47
Create Date: 2026-12-07 21:30:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a7d4c1e90f36'
down_revision = 'd5b2e8f31c47'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('vendor_profiles', schema=None) as batch_op:
        batch_op.add_column(sa.Column('rating_avg', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('rating_count', sa.Integer(), server_default='0', nullable=False))

    with op.batch_alter_table('packages', schema=None) as batch_op:
        batch_op.add_column(sa.Column('exclusions', sa.Text(), server_default='', nullable=False))
        batch_op.add_column(sa.Column('extra_charges', sa.Text(), server_default='', nullable=False))


def downgrade():
    with op.batch_alter_table('packages', schema=None) as batch_op:
        batch_op.drop_column('extra_charges')
        batch_op.drop_column('exclusions')

    with op.batch_alter_table('vendor_profiles', schema=None) as batch_op:
        batch_op.drop_column('rating_count')
        batch_op.drop_column('rating_avg')
