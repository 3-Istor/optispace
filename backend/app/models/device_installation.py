"""Installation ownership and durable commands, separate from presence telemetry."""
import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, Index, JSON, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class DeviceInstallation(Base):
    __tablename__ = "device_installation"

    device_id: Mapped[str] = mapped_column(ForeignKey("device.id"), primary_key=True)
    organization: Mapped[str]
    credential_hash: Mapped[str | None]
    last_contact_at: Mapped[datetime | None]
    boot_id: Mapped[str | None]
    wifi_ssid: Mapped[str | None]
    wifi_rssi: Mapped[int | None]
    wifi_networks: Mapped[list[dict]] = mapped_column(JSON, default=list)
    wifi_scanned_at: Mapped[datetime | None]
    audio_available: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    radar_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    radar_count: Mapped[int | None]
    radar_configs: Mapped[dict] = mapped_column(JSON, default=dict)
    radar_read_required: Mapped[list[int]] = mapped_column(JSON, default=list)
    latest_command_id: Mapped[uuid.UUID | None]


class DeviceCommand(Base):
    __tablename__ = "device_command"
    __table_args__ = (
        Index("uq_device_command_active", "device_id", unique=True,
              sqlite_where=text("status IN ('pending', 'running')"),
              postgresql_where=text("status IN ('pending', 'running')")),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    device_id: Mapped[str] = mapped_column(ForeignKey("device.id"))
    organization: Mapped[str]
    requested_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    kind: Mapped[str]
    payload: Mapped[dict] = mapped_column(JSON)
    # Wi-Fi credentials are encrypted, never included in the FM response, erased at termination.
    secret_payload: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(default="pending")
    created_at: Mapped[datetime]
    expires_at: Mapped[datetime]
    leased_boot_id: Mapped[str | None]
    finished_at: Mapped[datetime | None]
    error_code: Mapped[str | None]
