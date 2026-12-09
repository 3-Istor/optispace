from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AliasPath, BaseModel, ConfigDict, Field, SecretStr, field_validator

DeviceId = Annotated[str, Field(pattern=r"^esp32-[0-9A-F]{12}$")]
Gate = Annotated[int, Field(strict=True, ge=2, le=8)]
Threshold = Annotated[int, Field(strict=True, ge=0, le=100)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EnrollIn(StrictModel):
    device_id: DeviceId
    organization: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")


class AttachIn(StrictModel):
    space_id: UUID


class RadarConfig(StrictModel):
    moving_max_gate: Gate
    stationary_max_gate: Gate
    disappearance_s: int = Field(strict=True, ge=0, le=65535)
    moving_thresholds: list[Threshold] = Field(min_length=9, max_length=9)
    stationary_thresholds: list[Threshold] = Field(min_length=9, max_length=9)


class RadarSnapshot(StrictModel):
    radar_id: int = Field(strict=True, ge=1, le=3)
    revision: int = Field(strict=True, ge=0, le=2**32-1)
    gate_cm: Literal[20, 75] | None
    config: RadarConfig


class CommandIn(StrictModel):
    kind: Literal["read_radar", "set_range", "scan_wifi", "set_wifi", "identify", "test_detection"]
    radar_id: int = Field(default=1, strict=True, ge=1, le=3)
    moving_max_gate: Gate | None = None
    stationary_max_gate: Gate | None = None
    expected_revision: int | None = Field(default=None, strict=True, ge=0, le=2**32-1)
    expected_gate_cm: Literal[20, 75] | None = None
    ssid: str | None = Field(default=None, min_length=1, max_length=32)
    password: SecretStr | None = Field(default=None, min_length=8, max_length=63)


class CommandOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    kind: str
    radar_id: int | None = Field(default=None, validation_alias=AliasPath("payload", "radar_id"))
    status: str
    created_at: datetime
    expires_at: datetime
    finished_at: datetime | None
    error_code: str | None


class WifiNetwork(StrictModel):
    ssid: str = Field(min_length=1, max_length=32)
    rssi: int = Field(strict=True, ge=-127, le=0)
    security: Literal["personal", "enterprise", "open", "unsupported"]

    @field_validator("ssid")
    @classmethod
    def valid_ssid(cls, value):
        if not value.strip() or len(value.encode()) > 32 or any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError("Invalid SSID")
        return value


class InstallationOut(BaseModel):
    device_id: str
    space_id: UUID | None
    seal: str
    audio_available: bool
    control_ready: bool
    online: bool
    telemetry_online: bool
    last_contact_at: datetime | None
    wifi_ssid: str | None
    wifi_rssi: int | None
    wifi_networks: list[WifiNetwork]
    wifi_scanned_at: datetime | None
    radar_ids: list[int]
    radar_count: int | None = None
    radar_configs: dict[str, RadarSnapshot]
    radar_read_required: list[int]
    command: CommandOut | None
    wifi_change_available: bool


class ResultIn(StrictModel):
    command_id: UUID
    ok: bool
    error_code: str | None = Field(default=None, max_length=64, pattern=r"^[A-Z0-9_]+$")
    snapshot: RadarSnapshot | None = None
    networks: list[WifiNetwork] | None = Field(default=None, max_length=12)


class PollIn(StrictModel):
    device_id: DeviceId
    boot_id: str = Field(min_length=1, max_length=64)
    wifi_ssid: str = Field(max_length=32)
    wifi_rssi: int = Field(strict=True, ge=-127, le=0)
    radar_ids: list[Annotated[int, Field(strict=True, ge=1, le=3)]] = Field(max_length=3)
    result: ResultIn | None = None
