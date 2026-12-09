"""Tenant-scoped installation and a single expiring command per device.

The device initiates HTTPS polling (works through NAT). A separate per-device
credential is required: the shared telemetry key cannot read control commands.
"""
import hashlib
import hmac
import json
import secrets
from datetime import timedelta

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app import clock
from app.config import get_settings
from app.errors import DomainError
from app.models import Device, Space
from app.models.enums import SealState
from app.models.device_installation import DeviceCommand, DeviceInstallation
from app.schemas.installation import CommandIn, PollIn
from app.services import alerts, booking, occupancy

ACTIVE = ("pending", "running")


def _lock(db, device_id):
    device = db.get(Device, device_id, with_for_update=True, populate_existing=True)
    if device is None:
        raise DomainError(404, "DEVICE_NOT_FOUND")
    return device


def scoped(db, device_id, organization):
    device = _lock(db, device_id)
    install = db.get(DeviceInstallation, device_id, populate_existing=True)
    space = db.get(Space, device.space_id) if device.space_id else None
    if install is None or install.organization != organization or (space and space.organization != organization):
        raise DomainError(404, "DEVICE_NOT_FOUND")
    return device, install


def finish(command, status, code=None):
    command.status, command.error_code = status, code
    command.finished_at, command.secret_payload = clock.now(), None


def active_command(db, device_id):
    command = db.scalar(select(DeviceCommand).where(
        DeviceCommand.device_id == device_id, DeviceCommand.status.in_(ACTIVE)))
    if command and command.expires_at <= clock.now():
        finish(command, "expired", "COMMAND_EXPIRED")
        db.flush()
        return None
    return command


def invalidate(db, device_id):
    """Revokes control (company change); enrollment must be explicitly renewed."""
    install = db.get(DeviceInstallation, device_id)
    if install:
        install.audio_available = False
        install.radar_count = None
        install.credential_hash = None
        install.last_contact_at = None
        install.radar_ids, install.radar_configs = [], {}
        install.wifi_networks, install.wifi_scanned_at = [], None
    if command := active_command(db, device_id):
        finish(command, "failed", "DEVICE_REASSIGNED")


def enroll(db, body):
    device = db.get(Device, body.device_id)
    if device is None:
        # Preparing an object does not prove that its presence telemetry is online.
        device = Device(id=body.device_id, last_seen_at=clock.now() - timedelta(seconds=30))
        db.add(device)
        db.flush()
    _lock(db, device.id)
    if device.space_id and db.get(Space, device.space_id).organization != body.organization:
        device.space_id, device.seal = None, SealState.SEALED  # leaves the previous company's space
    invalidate(db, device.id)
    install = db.get(DeviceInstallation, device.id) or DeviceInstallation(device_id=device.id)
    install.organization = body.organization
    token = secrets.token_urlsafe(32)
    install.credential_hash = hashlib.sha256(token.encode()).hexdigest()
    db.add(install)
    db.commit()
    return {"device_id": device.id, "control_token": token,
            "installation_path": f"/admin/spaces?device={device.id}"}


def online(install):
    return install.last_contact_at is not None and clock.now() - install.last_contact_at < timedelta(seconds=30)


def create_space(db, device_id, organization, body):
    """Only a staff-prepared, unassigned device may be commissioned by its FM."""
    device, install = scoped(db, device_id, organization)
    if not install.credential_hash:  # revoked box: staff must re-enroll it
        raise DomainError(404, "DEVICE_NOT_FOUND")
    if device.space_id:
        raise DomainError(409, "DEVICE_ALREADY_ASSIGNED")
    space = Space(organization=organization, **body.model_dump())
    db.add(space)
    booking.save_space(db, space)
    device.space_id = space.id  # FM explicitly unseals after checking the installation.
    alerts.on_space_available(db, space, clock.now())
    db.commit()
    return space


def _space_has_device(db, space_id):
    return db.scalar(select(Device.id).where(Device.space_id == space_id)) is not None


def attach(db, device_id, organization, space_id):
    """Attach a prepared box to an existing, box-less space; the token and seal are kept."""
    device, install = scoped(db, device_id, organization)
    if not install.credential_hash:  # revoked box: staff must re-enroll it
        raise DomainError(404, "DEVICE_NOT_FOUND")
    if device.space_id:
        raise DomainError(409, "DEVICE_ALREADY_ASSIGNED")
    space = db.get(Space, space_id)
    if space is None or space.organization != organization:
        raise DomainError(404, "SPACE_NOT_FOUND")
    if _space_has_device(db, space_id):
        raise DomainError(409, "SPACE_HAS_DEVICE")
    device.space_id = space_id
    try:
        db.commit()  # device.space_id is unique: a concurrent attach lands here
    except IntegrityError:
        db.rollback()
        raise DomainError(409, "SPACE_HAS_DEVICE") from None
    return space


def view(db, device_id, organization):
    device, install = scoped(db, device_id, organization)
    active_command(db, device_id)
    latest = db.get(DeviceCommand, install.latest_command_id) if install.latest_command_id else None
    if latest and latest.organization != organization:
        latest = None
    db.commit()
    return {"device_id": device.id, "space_id": device.space_id, "seal": device.seal,
            "audio_available": install.audio_available, "control_ready": bool(install.credential_hash), "online": online(install),
            "telemetry_online": clock.now() - device.last_seen_at < occupancy.STALE_AFTER,
            "last_contact_at": install.last_contact_at, "wifi_ssid": install.wifi_ssid,
            "wifi_rssi": install.wifi_rssi, "radar_ids": install.radar_ids, "radar_count": install.radar_count,
            "wifi_networks": install.wifi_networks, "wifi_scanned_at": install.wifi_scanned_at,
            "radar_configs": install.radar_configs, "command": latest,
            "radar_read_required": install.radar_read_required,
            "wifi_change_available": bool(get_settings().device_command_key.get_secret_value())}


def _cipher():
    try:
        return Fernet(get_settings().device_command_key.get_secret_value().encode())
    except (ValueError, TypeError):
        raise DomainError(503, "WIFI_CONFIGURATION_UNAVAILABLE") from None


def enqueue(db, device_id, user, body: CommandIn):
    device, install = scoped(db, device_id, user.organization)
    if not install.credential_hash:
        raise DomainError(409, "DEVICE_CONTROL_NOT_READY")
    if not online(install):
        raise DomainError(409, "DEVICE_OFFLINE")
    if active_command(db, device_id):
        raise DomainError(409, "COMMAND_IN_PROGRESS")
    payload, secret = {}, None
    if body.kind in ("identify", "test_detection") and not install.audio_available:
        raise DomainError(409, "AUDIO_UNAVAILABLE")
    if body.kind == "set_wifi":
        if not body.ssid or not body.ssid.strip() or len(body.ssid.encode()) > 32 or body.password is None:
            raise DomainError(422, "INVALID_WIFI")
        password = body.password.get_secret_value()
        if any(ord(c) < 32 or ord(c) > 126 for c in password):
            raise DomainError(422, "INVALID_WIFI")
        payload = {"ssid": body.ssid}
        secret = _cipher().encrypt(json.dumps({"password": password}).encode()).decode()
    elif body.kind in ("read_radar", "set_range", "test_detection"):
        if body.radar_id not in install.radar_ids:
            raise DomainError(409, "RADAR_UNAVAILABLE")
        payload = {"radar_id": body.radar_id}
        if body.kind == "set_range":
            if body.radar_id in install.radar_read_required:
                raise DomainError(409, "RADAR_READ_REQUIRED")
            current = install.radar_configs.get(str(body.radar_id))
            if not current or None in (body.moving_max_gate, body.stationary_max_gate,
                                       body.expected_revision, body.expected_gate_cm):
                raise DomainError(409, "RADAR_READ_REQUIRED")
            if (current["revision"], current["gate_cm"]) != (body.expected_revision, body.expected_gate_cm):
                raise DomainError(409, "RADAR_CONFIG_CHANGED")
            payload |= body.model_dump(include={"moving_max_gate", "stationary_max_gate", "expected_revision", "expected_gate_cm"})
            payload["before"] = current["config"]
        if body.kind in ("read_radar", "set_range"):
            install.radar_read_required = sorted(set(install.radar_read_required + [body.radar_id]))
    now = clock.now()
    command = DeviceCommand(device_id=device.id, organization=user.organization, requested_by=user.id,
                            kind=body.kind, payload=payload, secret_payload=secret, created_at=now,
                            expires_at=now + timedelta(seconds=120))
    db.add(command)
    try:
        db.flush()
        install.latest_command_id = command.id
        db.commit()
    except IntegrityError:
        db.rollback()
        raise DomainError(409, "COMMAND_IN_PROGRESS") from None
    return command


def _result(db, install, body, command):
    result = body.result
    if not command or command.id != result.command_id or command.status != "running":
        # A duplicate report after a lost response is harmless; it cannot complete another job.
        return
    if command.leased_boot_id != body.boot_id:
        finish(command, "failed", "DEVICE_RESTARTED")
        return
    if not result.ok:
        finish(command, "failed", result.error_code or "DEVICE_COMMAND_FAILED")
        return
    if command.kind == "scan_wifi":
        if result.networks is None:
            finish(command, "failed", "WIFI_SCAN_NOT_CONFIRMED")
            return
        strongest = {}
        for network in sorted(result.networks, key=lambda n: n.rssi, reverse=True):
            strongest.setdefault(network.ssid, network.model_dump())
        install.wifi_networks = list(strongest.values())
        install.wifi_scanned_at = clock.now()
    elif command.kind == "set_wifi":
        if body.wifi_ssid != command.payload["ssid"]:
            finish(command, "failed", "WIFI_NOT_CONFIRMED")
            return
    elif command.kind in ("read_radar", "set_range"):
        snapshot = result.snapshot
        if snapshot is None or snapshot.radar_id != command.payload["radar_id"]:
            finish(command, "failed", "RADAR_NOT_CONFIRMED")
            return
        current = snapshot.model_dump()
        if command.kind == "set_range":
            expected = {**command.payload["before"], **{k: command.payload[k] for k in ("moving_max_gate", "stationary_max_gate")}}
            if current["config"] != expected or current["gate_cm"] != command.payload["expected_gate_cm"]:
                finish(command, "failed", "RADAR_NOT_CONFIRMED")
                return
        install.radar_configs = {**install.radar_configs, str(snapshot.radar_id): current}
        install.radar_read_required = [i for i in install.radar_read_required if i != snapshot.radar_id]
    finish(command, "succeeded")


def poll(db, body: PollIn, token, *, audio_available=False, radar_count=None):
    # Same 401 for missing/unknown/mismatched devices; never accept DEVICE_API_KEY here.
    device = db.get(Device, body.device_id, with_for_update=True, populate_existing=True)
    install = db.get(DeviceInstallation, body.device_id, populate_existing=True)
    digest = hashlib.sha256(token.encode()).hexdigest()
    if not device or not install or not install.credential_hash or not hmac.compare_digest(digest, install.credential_hash):
        raise DomainError(401, "INVALID_DEVICE_TOKEN")
    if device.space_id and db.get(Space, device.space_id).organization != install.organization:
        raise DomainError(401, "INVALID_DEVICE_TOKEN")
    command = active_command(db, device.id)
    if command and command.status == "running" and command.leased_boot_id != body.boot_id:
        finish(command, "failed", "DEVICE_RESTARTED")
        command = None
    if body.result:
        _result(db, install, body, command)
    if install.boot_id != body.boot_id:
        install.radar_configs = {}
        install.wifi_networks, install.wifi_scanned_at = [], None
    install.boot_id, install.last_contact_at = body.boot_id, clock.now()
    install.wifi_ssid, install.wifi_rssi = body.wifi_ssid, body.wifi_rssi
    install.radar_ids = sorted(set(body.radar_ids))
    install.radar_count = radar_count
    install.audio_available = audio_available
    outgoing = None
    if command and command.status in ACTIVE:
        command.status, command.leased_boot_id = "running", body.boot_id
        payload = {k: v for k, v in command.payload.items() if k != "before"}
        if command.secret_payload:
            try:
                payload |= json.loads(_cipher().decrypt(command.secret_payload.encode()))
            except InvalidToken:
                finish(command, "failed", "WIFI_CONFIGURATION_UNAVAILABLE")
        if command.status == "running":
            outgoing = {"id": str(command.id), "kind": command.kind, "payload": payload,
                        "ttl_s": max(0, int((command.expires_at - clock.now()).total_seconds()))}
    db.commit()
    return {"command": outgoing}
