"""IOT-104: additive device installation/control tables (0007/0008 used by open PRs)."""
from alembic import op
import sqlalchemy as sa

revision = "0104"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("device_installation",
        sa.Column("device_id", sa.String(), sa.ForeignKey("device.id"), primary_key=True),
        sa.Column("organization", sa.String(), nullable=False),
        sa.Column("credential_hash", sa.String()),
        sa.Column("last_contact_at", sa.DateTime(timezone=True)),
        sa.Column("boot_id", sa.String()), sa.Column("wifi_ssid", sa.String()), sa.Column("wifi_rssi", sa.Integer()),
        sa.Column("wifi_networks", sa.JSON(), nullable=False), sa.Column("wifi_scanned_at", sa.DateTime(timezone=True)),
        sa.Column("radar_ids", sa.JSON(), nullable=False), sa.Column("radar_configs", sa.JSON(), nullable=False),
        sa.Column("radar_read_required", sa.JSON(), nullable=False),
        sa.Column("latest_command_id", sa.Uuid()))
    op.create_table("device_command",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("device_id", sa.String(), sa.ForeignKey("device.id"), nullable=False),
        sa.Column("organization", sa.String(), nullable=False),
        sa.Column("requested_by", sa.Uuid(), sa.ForeignKey("app_user.id"), nullable=False),
        sa.Column("kind", sa.String(), nullable=False), sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("secret_payload", sa.Text()), sa.Column("status", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("leased_boot_id", sa.String()), sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("error_code", sa.String()))
    # New empty table, no concurrent index build needed.
    active = sa.text("status IN ('pending', 'running')")
    op.create_index("uq_device_command_active", "device_command", ["device_id"], unique=True,
                    postgresql_where=active, sqlite_where=active)


def downgrade():
    op.drop_table("device_command")
    op.drop_table("device_installation")
