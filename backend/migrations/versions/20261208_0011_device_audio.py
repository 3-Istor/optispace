"""Advertised device audio capability, including existing installations."""
from alembic import op
import sqlalchemy as sa

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("device_installation", sa.Column("audio_available", sa.Boolean(),
                  nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column("device_installation", "audio_available")
