"""Number of configured radar UARTs, including sensors yet to respond."""
from alembic import op
import sqlalchemy as sa

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("device_installation", sa.Column("radar_count", sa.Integer(), nullable=True))


def downgrade():
    op.drop_column("device_installation", "radar_count")
