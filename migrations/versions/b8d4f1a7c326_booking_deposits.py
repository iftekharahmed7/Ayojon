"""booking deposits (pay within 24 hours after the vendor accepts a date)

Revision ID: b8d4f1a7c326
Revises: a6e2c9d4b715
Create Date: 2026-12-28 16:00:00.000000

down_revision is the payment hold add-on (a6e2c9d4b715). If you did NOT add that one, use 'd3a9e5b7c214'
(vendor Google add-on), or '420ac4607071' if you have neither. Check: python -m flask db heads (one line).
"""
from alembic import op
import sqlalchemy as sa

revision = 'b8d4f1a7c326'
down_revision = 'a6e2c9d4b715'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('booking_deposits',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('booking_request_id', sa.Integer(), nullable=False),
    sa.Column('amount', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('pay_by', sa.DateTime(), nullable=False),
    sa.Column('state', sa.String(length=10), server_default='unpaid', nullable=False),
    sa.Column('provider', sa.String(length=30), nullable=True),
    sa.Column('payment_id', sa.String(length=100), nullable=True),
    sa.Column('merchant_reference', sa.String(length=100), nullable=True),
    sa.Column('transaction_id', sa.String(length=150), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('paid_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['booking_request_id'], ['booking_requests.id'], name=op.f('fk_booking_deposits_booking_request_id_booking_requests'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_booking_deposits')),
    sa.UniqueConstraint('booking_request_id', name=op.f('uq_booking_deposits_booking_request_id'))
    )
    with op.batch_alter_table('booking_deposits', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_booking_deposits_payment_id'), ['payment_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_booking_deposits_state'), ['state'], unique=False)


def downgrade():
    with op.batch_alter_table('booking_deposits', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_booking_deposits_state'))
        batch_op.drop_index(batch_op.f('ix_booking_deposits_payment_id'))
    op.drop_table('booking_deposits')
