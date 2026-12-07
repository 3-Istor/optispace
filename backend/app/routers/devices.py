from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app import clock
from app.database import get_db
from app.models import AppUser, Device, Space
from app.models.device_installation import DeviceInstallation
from app.schemas.devices import DeviceDetail, DeviceOut, DevicePatch, UnsealIn
from app.security import fm_or_staff, require_fm
from app.services import devices, occupancy

router = APIRouter(tags=["devices"])


def _out(db: Session, device: Device, now: datetime, staff: bool) -> dict:
    space = db.get(Space, device.space_id) if device.space_id else None
    install = db.get(DeviceInstallation, device.id)
    return {
        "id": device.id,
        "organization": install.organization if install else space.organization if space else None,
        "space": {
            "id": space.id, "code": space.code, "name": None if staff else space.name, "organization": space.organization,
        } if space else None,
        "seal": device.seal,
        "online": now - device.last_seen_at < occupancy.STALE_AFTER,
        "firmware_version": device.firmware_version,
        "first_seen_at": device.first_seen_at,
        "last_seen_at": device.last_seen_at,
    }


@router.get("/devices", response_model=list[DeviceOut])
def list_devices(user: AppUser = Depends(fm_or_staff), db: Session = Depends(get_db)):
    now = clock.now()
    devices.notify_offline(db, now)
    db.commit()
    query = select(Device).order_by(Device.id)
    if user.organization is not None:
        query = query.outerjoin(Space, Device.space_id == Space.id).outerjoin(
            DeviceInstallation, DeviceInstallation.device_id == Device.id,
        ).where(or_(
            DeviceInstallation.organization == user.organization,
            and_(DeviceInstallation.device_id.is_(None), Space.organization == user.organization),
        ))
    return [_out(db, device, now, user.organization is None) for device in db.scalars(query)]


@router.get("/devices/{device_id}", response_model=DeviceDetail)
def read_device(device_id: str, user: AppUser = Depends(require_fm), db: Session = Depends(get_db)):
    now = clock.now()
    device = devices.get(db, device_id, user.organization)
    return {**_out(db, device, now, False), "state": devices.state_payload(db, device, now)}


@router.patch("/devices/{device_id}", response_model=DeviceOut)
def assign_device(device_id: str, body: DevicePatch, user: AppUser = Depends(require_fm), db: Session = Depends(get_db)):
    device = devices.assign(db, device_id, body.space_id, user.organization)
    db.commit()
    return _out(db, device, clock.now(), False)


@router.post("/devices/{device_id}/seal", response_model=DeviceOut)
def seal_device(device_id: str, user: AppUser = Depends(require_fm), db: Session = Depends(get_db)):
    device = devices.seal(db, device_id, user.organization)
    db.commit()
    return _out(db, device, clock.now(), False)


@router.post("/devices/{device_id}/unseal", response_model=DeviceOut)
def unseal_device(
    device_id: str, body: UnsealIn | None = None, user: AppUser = Depends(require_fm), db: Session = Depends(get_db),
):
    # Password re-entry is postponed (spec §13): an explicit confirmation is required.
    if body is None or not body.confirm:
        raise HTTPException(status_code=400, detail="CONFIRMATION_REQUIRED")
    device = devices.unseal(db, device_id, user.organization)
    db.commit()
    return _out(db, device, clock.now(), False)
