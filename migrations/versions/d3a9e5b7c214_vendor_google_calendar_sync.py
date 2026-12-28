"""vendor google calendar sync (add-on for Module 3, feature 4)

Revision ID: d3a9e5b7c214
Revises: 420ac4607071
Create Date: 2026-12-28 10:00:00.000000

If the team adds another migration, change down_revision below to the newest revision so there is
only one head. Check with:  python -m flask db heads
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'd3a9e5b7c214'
down_revision = '420ac4607071'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('vendor_google_links',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('vendor_id', sa.Integer(), nullable=False),
    sa.Column('choice', sa.String(length=12), nullable=False),
    sa.Column('google_email', sa.String(length=255), server_default='', nullable=False),
    sa.Column('refresh_token', sa.Text(), nullable=True),
    sa.Column('access_token', sa.Text(), nullable=True),
    sa.Column('token_expires_at', sa.DateTime(), nullable=True),
    sa.Column('calendar_id', sa.String(length=255), nullable=True),
    sa.Column('decided_at', sa.DateTime(), nullable=False),
    sa.Column('last_synced_at', sa.DateTime(), nullable=True),
    sa.Column('last_error', sa.String(length=255), server_default='', nullable=False),
    sa.ForeignKeyConstraint(['vendor_id'], ['vendor_profiles.id'], name=op.f('fk_vendor_google_links_vendor_id_vendor_profiles'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_vendor_google_links')),
    sa.UniqueConstraint('vendor_id', name=op.f('uq_vendor_google_links_vendor_id'))
    )
    op.create_table('vendor_google_events',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('link_id', sa.Integer(), nullable=False),
    sa.Column('booking_id', sa.Integer(), nullable=False),
    sa.Column('google_event_id', sa.String(length=255), nullable=False),
    sa.Column('html_link', sa.String(length=500), server_default='', nullable=False),
    sa.Column('fingerprint', sa.String(length=64), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['booking_id'], ['booking_requests.id'], name=op.f('fk_vendor_google_events_booking_id_booking_requests'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['link_id'], ['vendor_google_links.id'], name=op.f('fk_vendor_google_events_link_id_vendor_google_links'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_vendor_google_events')),
    sa.UniqueConstraint('link_id', 'booking_id', name=op.f('uq_vendor_google_events_link_id'))
    )
    with op.batch_alter_table('vendor_google_events', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_vendor_google_events_booking_id'), ['booking_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_vendor_google_events_link_id'), ['link_id'], unique=False)


def downgrade():
    with op.batch_alter_table('vendor_google_events', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_vendor_google_events_link_id'))
        batch_op.drop_index(batch_op.f('ix_vendor_google_events_booking_id'))
    op.drop_table('vendor_google_events')
    op.drop_table('vendor_google_links')
