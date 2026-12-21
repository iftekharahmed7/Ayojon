"""Module 3: vendor plans, reviews, notifications and emails, Google Calendar sync; Module 4: bKash paymentID

Vendor ratings start again from the real reviews: the numbers before this were demo numbers, and
"Verified Reviews & Ratings" means every star comes from a completed booking. Run
`flask seed --demo` afterwards to get demo reviews on your demo vendors.

Revision ID: 5203259a8b99
Revises: 47c955e6f613
Create Date: 2026-12-21 16:53:21.658445

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '5203259a8b99'
down_revision = '47c955e6f613'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('calendar_connections',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('google_email', sa.String(length=255), server_default='', nullable=False),
    sa.Column('refresh_token', sa.Text(), nullable=False),
    sa.Column('access_token', sa.Text(), nullable=True),
    sa.Column('token_expires_at', sa.DateTime(), nullable=True),
    sa.Column('calendar_id', sa.String(length=255), nullable=True),
    sa.Column('connected_at', sa.DateTime(), nullable=False),
    sa.Column('last_synced_at', sa.DateTime(), nullable=True),
    sa.Column('last_error', sa.String(length=255), server_default='', nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_calendar_connections_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_calendar_connections')),
    sa.UniqueConstraint('user_id', name=op.f('uq_calendar_connections_user_id'))
    )
    op.create_table('email_log',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=True),
    sa.Column('to_email', sa.String(length=255), nullable=False),
    sa.Column('subject', sa.String(length=200), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('kind', sa.String(length=40), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('error', sa.String(length=255), server_default='', nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('sent_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_email_log_user_id_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_email_log'))
    )
    with op.batch_alter_table('email_log', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_email_log_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_email_log_kind'), ['kind'], unique=False)
        batch_op.create_index(batch_op.f('ix_email_log_status'), ['status'], unique=False)
        batch_op.create_index(batch_op.f('ix_email_log_user_id'), ['user_id'], unique=False)

    op.create_table('reminder_log',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('key', sa.String(length=80), nullable=False),
    sa.Column('sent_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_reminder_log_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_reminder_log')),
    sa.UniqueConstraint('user_id', 'key', name=op.f('uq_reminder_log_user_id'))
    )
    with op.batch_alter_table('reminder_log', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_reminder_log_user_id'), ['user_id'], unique=False)

    op.create_table('calendar_event_links',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('connection_id', sa.Integer(), nullable=False),
    sa.Column('source_key', sa.String(length=40), nullable=False),
    sa.Column('google_event_id', sa.String(length=255), nullable=False),
    sa.Column('fingerprint', sa.String(length=64), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['connection_id'], ['calendar_connections.id'], name=op.f('fk_calendar_event_links_connection_id_calendar_connections'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_calendar_event_links')),
    sa.UniqueConstraint('connection_id', 'source_key', name=op.f('uq_calendar_event_links_connection_id'))
    )
    with op.batch_alter_table('calendar_event_links', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_calendar_event_links_connection_id'), ['connection_id'], unique=False)

    op.create_table('plan_payments',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('vendor_id', sa.Integer(), nullable=False),
    sa.Column('plan', sa.String(length=20), nullable=False),
    sa.Column('months', sa.Integer(), nullable=False),
    sa.Column('amount', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('provider', sa.String(length=20), nullable=False),
    sa.Column('invoice_number', sa.String(length=40), nullable=False),
    sa.Column('payment_id', sa.String(length=100), nullable=True),
    sa.Column('trx_id', sa.String(length=100), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('period_start', sa.Date(), nullable=True),
    sa.Column('period_end', sa.Date(), nullable=True),
    sa.Column('receipt_emailed', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('paid_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['vendor_id'], ['vendor_profiles.id'], name=op.f('fk_plan_payments_vendor_id_vendor_profiles'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_plan_payments')),
    sa.UniqueConstraint('invoice_number', name=op.f('uq_plan_payments_invoice_number')),
    sa.UniqueConstraint('payment_id', name=op.f('uq_plan_payments_payment_id')),
    sa.UniqueConstraint('trx_id', name=op.f('uq_plan_payments_trx_id'))
    )
    with op.batch_alter_table('plan_payments', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_plan_payments_status'), ['status'], unique=False)
        batch_op.create_index(batch_op.f('ix_plan_payments_vendor_id'), ['vendor_id'], unique=False)

    op.create_table('vendor_profile_views',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('vendor_id', sa.Integer(), nullable=False),
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('views', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['vendor_id'], ['vendor_profiles.id'], name=op.f('fk_vendor_profile_views_vendor_id_vendor_profiles'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_vendor_profile_views')),
    sa.UniqueConstraint('vendor_id', 'day', name=op.f('uq_vendor_profile_views_vendor_id'))
    )
    with op.batch_alter_table('vendor_profile_views', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_vendor_profile_views_vendor_id'), ['vendor_id'], unique=False)

    op.create_table('reviews',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('booking_request_id', sa.Integer(), nullable=False),
    sa.Column('vendor_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('rating', sa.Integer(), nullable=False),
    sa.Column('text', sa.Text(), server_default='', nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint('rating >= 1 AND rating <= 5', name=op.f('ck_reviews_rating_range')),
    sa.ForeignKeyConstraint(['booking_request_id'], ['booking_requests.id'], name=op.f('fk_reviews_booking_request_id_booking_requests'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_reviews_user_id_users'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['vendor_id'], ['vendor_profiles.id'], name=op.f('fk_reviews_vendor_id_vendor_profiles'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_reviews')),
    sa.UniqueConstraint('booking_request_id', name=op.f('uq_reviews_booking_request_id'))
    )
    with op.batch_alter_table('reviews', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_reviews_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_reviews_user_id'), ['user_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_reviews_vendor_id'), ['vendor_id'], unique=False)

    with op.batch_alter_table('payment_transactions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('provider_payment_id', sa.String(length=100), nullable=True))
        batch_op.create_unique_constraint(batch_op.f('uq_payment_transactions_provider_payment_id'), ['provider_payment_id'])

    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('email_notifications', sa.Boolean(), server_default=sa.true(), nullable=False))

    with op.batch_alter_table('vendor_profiles', schema=None) as batch_op:
        batch_op.add_column(sa.Column('plan', sa.String(length=20), server_default='free', nullable=False))
        batch_op.add_column(sa.Column('plan_expires_on', sa.Date(), nullable=True))

    # No review exists yet, so no vendor has a verified rating yet.
    op.execute("UPDATE vendor_profiles SET rating_avg = NULL, rating_count = 0")



def downgrade():
    with op.batch_alter_table('vendor_profiles', schema=None) as batch_op:
        batch_op.drop_column('plan_expires_on')
        batch_op.drop_column('plan')

    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('email_notifications')

    with op.batch_alter_table('payment_transactions', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('uq_payment_transactions_provider_payment_id'), type_='unique')
        batch_op.drop_column('provider_payment_id')

    with op.batch_alter_table('reviews', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_reviews_vendor_id'))
        batch_op.drop_index(batch_op.f('ix_reviews_user_id'))
        batch_op.drop_index(batch_op.f('ix_reviews_created_at'))

    op.drop_table('reviews')
    with op.batch_alter_table('vendor_profile_views', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_vendor_profile_views_vendor_id'))

    op.drop_table('vendor_profile_views')
    with op.batch_alter_table('plan_payments', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_plan_payments_vendor_id'))
        batch_op.drop_index(batch_op.f('ix_plan_payments_status'))

    op.drop_table('plan_payments')
    with op.batch_alter_table('calendar_event_links', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_calendar_event_links_connection_id'))

    op.drop_table('calendar_event_links')
    with op.batch_alter_table('reminder_log', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_reminder_log_user_id'))

    op.drop_table('reminder_log')
    with op.batch_alter_table('email_log', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_email_log_user_id'))
        batch_op.drop_index(batch_op.f('ix_email_log_status'))
        batch_op.drop_index(batch_op.f('ix_email_log_kind'))
        batch_op.drop_index(batch_op.f('ix_email_log_created_at'))

    op.drop_table('email_log')
    op.drop_table('calendar_connections')
