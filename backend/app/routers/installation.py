from fastapi import APIRouter, Depends, Header
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.database import get_db
from app.errors import DomainError
from app.models import AppUser
from app.models.device_installation import DeviceInstallation
from app.schemas.installation import AttachIn, CommandIn, CommandOut, DeviceId, EnrollIn, InstallationOut, PollIn
from app.schemas.spaces import SpaceIn, SpaceOut
from app.security import require_fm, require_staff
from app.services import installation as service
from app.routers.spaces import space_out


class PrivateConfigurationRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        async def route(request):
            try:
                response = await handler(request)
            except RequestValidationError:
                # FastAPI's default validation response includes the raw submitted password.
                raise DomainError(422, "INVALID_CONFIGURATION") from None
            response.headers["Cache-Control"] = "no-store"
            return response
        return route


router = APIRouter(tags=["installation"], route_class=PrivateConfigurationRoute)


@router.post("/staff/device-installations", dependencies=[Depends(require_staff)])
def enroll(body: EnrollIn, db: Session = Depends(get_db)):
    """Factory enrollment/rotation: token shown once, to provision privately on the device."""
    return service.enroll(db, body)


@router.get("/installations", response_model=list[InstallationOut])
def list_installations(user: AppUser = Depends(require_fm), db: Session = Depends(get_db)):
    ids = db.scalars(select(DeviceInstallation.device_id).where(
        DeviceInstallation.organization == user.organization).order_by(DeviceInstallation.device_id)).all()
    results = []
    for device_id in ids:
        try:
            results.append(service.view(db, device_id, user.organization))
        except DomainError as exc:
            if exc.status != 404:
                raise
    return results


@router.get("/installations/{device_id}", response_model=InstallationOut)
def read_installation(device_id: DeviceId, user: AppUser = Depends(require_fm), db: Session = Depends(get_db)):
    return service.view(db, device_id, user.organization)


@router.post("/installations/{device_id}/commands", status_code=201, response_model=CommandOut)
def command(device_id: DeviceId, body: CommandIn, user: AppUser = Depends(require_fm), db: Session = Depends(get_db)):
    return service.enqueue(db, device_id, user, body)


@router.post("/installations/{device_id}/space", status_code=201, response_model=SpaceOut)
def create_space(device_id: DeviceId, body: SpaceIn, user: AppUser = Depends(require_fm), db: Session = Depends(get_db)):
    """FM may commission only an unassigned device explicitly enrolled for their company by staff."""
    space = service.create_space(db, device_id, user.organization, body)
    return space_out(db, space, clock.now(), fm=True)


@router.post("/installations/{device_id}/attach", response_model=SpaceOut)
def attach(device_id: DeviceId, body: AttachIn, user: AppUser = Depends(require_fm), db: Session = Depends(get_db)):
    space = service.attach(db, device_id, user.organization, body.space_id)
    return space_out(db, space, clock.now(), fm=True)


@router.post("/device-control/poll")
def device_poll(body: PollIn, x_device_token: str = Header(default=""),
                x_device_audio: str = Header(default=""), x_device_radar_count: int | None = Header(default=None, ge=1, le=3),
                db: Session = Depends(get_db)):
    """Only this machine route bypasses SSO; authenticated with a unique device token."""
    return service.poll(db, body, x_device_token, audio_available=x_device_audio == "1", radar_count=x_device_radar_count)
