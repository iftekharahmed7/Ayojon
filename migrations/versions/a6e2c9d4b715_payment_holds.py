"""payment holds (pay the deposit within 24 hours add-on)

Revision ID: a6e2c9d4b715
Revises: d3a9e5b7c214
Create Date: 2026-12-28 12:00:00.000000

down_revision is the vendor Google add-on's migration d3a9e5b7c214. If you did NOT add that one,
change it to '420ac4607071'. Check with: python -m flask db heads  (one line).
"""
from alembic import op
import sqlalchemy as sa

revision = 'a6e2c9d4b715'
down_revision = 'd3a9e5b7c214'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('payment_holds',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('booking_id', sa.Integer(), nullable=False),
    sa.Column('pay_by', sa.DateTime(), nullable=False),
    sa.Column('state', sa.String(length=10), server_default='open', nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('closed_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['booking_id'], ['bookings.id'], name=op.f('fk_payment_holds_booking_id_bookings'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_payment_holds')),
    sa.UniqueConstraint('booking_id', name=op.f('uq_payment_holds_booking_id'))
    )
    with op.batch_alter_table('payment_holds', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_payment_holds_state'), ['state'], unique=False)


def downgrade():
    with op.batch_alter_table('payment_holds', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_payment_holds_state'))
    op.drop_table('payment_holds')
