"""merge member 3 and member 4 migrations

Revision ID: 205c3274d1dd
Revises: 2129658ae2fa, b9f3a6c2d871
Create Date: 2026-12-18 18:07:04.256649

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '205c3274d1dd'
down_revision = ('2129658ae2fa', 'b9f3a6c2d871')
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
