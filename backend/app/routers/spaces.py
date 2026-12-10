import datetime as dt
from types import SimpleNamespace
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app import clock
from app.database import get_db
from app.models import AbsenceEpisode, AppUser, Device, Notification, Observation, Reservation, Space, SpaceStatus
from app.models.enums import ReservationStatus, SpaceType
from app.schemas.spaces import (
    CurrentReservation, DayReservation, EpisodeOut, History, HistoryReservation, ObservationOut, SpaceDetail, SpaceIn,
    SpaceOut, SpacePatch,
)
from app.security import member, require_fm
from app.services import absence, alerts, booking, devices, occupancy
from app.services.notifications import PARIS

router = APIRouter(tags=["spaces"], dependencies=[Depends(member)])

FIELDS = ("id", "name", "type", "description", "capacity", "floor", "equipment", "is_active")


def _name(db: Session, user_id: UUID) -> str | None:
    user = db.get(AppUser, user_id)
    return user.display_name or user.email


def _evaluate(db: Session, spaces: list[Space], now: dt.datetime) -> None:
    """Absence deadlines are evaluated by the requests that read a space (no background job)."""
    for space in sorted(spaces, key=lambda s: s.id):  # a fixed order keeps row locks deadlock-free
        absence.evaluate_space(db, space.id, now)
    db.commit()


def space_out(db: Session, space: Space, now: dt.datetime, fm: bool) -> SpaceOut:
    lo, hi = booking.duration_bounds(db, space)
    status = db.get(SpaceStatus, space.id)
    current = None
    if r := booking.current_reservation(db, space.id, now):
        episode = booking.pending_episode(db, r.id)
        current = CurrentReservation(
            id=r.id, start_at=r.start_at, end_at=r.end_at, release_at=episode.deadline_at if episode else None,
            booker_name=_name(db, r.user_id) if fm else None,
        )
    return SpaceOut(
        **{field: getattr(space, field) for field in FIELDS}, code=space.code, min_duration_min=lo, max_duration_min=hi,
        min_duration_override=space.min_duration_min if fm else None,
        max_duration_override=space.max_duration_min if fm else None,
        space_state=occupancy.space_state(db, space, now),
        occupancy_fresh_at=status.last_observation_at if status else None, current_reservation=current,
    )


def _space(db: Session, space_id: UUID, user: AppUser) -> Space:
    space = booking.space_in(db, space_id, user.organization)
    if not (space.is_active or user.is_fm):
        raise HTTPException(status_code=404, detail="SPACE_NOT_FOUND")
    return space


@router.get("/spaces", response_model=list[SpaceOut])
def list_spaces(
    type: SpaceType | None = None,
    min_capacity: int | None = None,
    floor: int | None = None,
    equipment: list[str] = Query(default=[]),
    user: AppUser = Depends(member),
    db: Session = Depends(get_db),
):
    """Inactive spaces only for facility managers; a space has every `equipment` asked."""
    now, fm = clock.now(), user.is_fm
    spaces = booking.find_spaces(db, user.organization, type, min_capacity, floor, equipment, active_only=not fm)
    devices.notify_offline(db, now)  # committed by _evaluate
    _evaluate(db, spaces, now)
    return [space_out(db, s, now, fm) for s in spaces]


@router.get("/spaces/availability", response_model=list[SpaceOut])
def availability(
    start_at: AwareDatetime,
    end_at: AwareDatetime,
    type: SpaceType | None = None,
    min_capacity: int | None = None,
    floor: int | None = None,
    equipment: list[str] = Query(default=[]),
    user: AppUser = Depends(member),
    db: Session = Depends(get_db),
):
    """Active spaces free on [start_at, end_at[ whose durations allow it; 422 INVALID_SLOT."""
    now = clock.now()
    spaces = booking.free_spaces(db, user.organization, start_at, end_at, type, min_capacity, floor, equipment, now)
    _evaluate(db, spaces, now)
    return [space_out(db, s, now, user.is_fm) for s in spaces]


@router.get("/spaces/{space_id}", response_model=SpaceDetail)
def read_space(
    space_id: UUID,
    date: dt.date | None = None,
    user: AppUser = Depends(member),
    db: Session = Depends(get_db),
):
    """The space and the reservations of `date` (Paris day, default today), cancelled ones excluded."""
    now, fm = clock.now(), user.is_fm
    space = _space(db, space_id, user)
    _evaluate(db, [space], now)
    day = date or now.astimezone(PARIS).date()
    start = dt.datetime.combine(day, dt.time(), PARIS)
    end = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(), PARIS)
    reservations = db.scalars(select(Reservation).where(
        Reservation.space_id == space.id, Reservation.status != ReservationStatus.CANCELLED,
        Reservation.start_at < end, Reservation.end_at > start,
    ).order_by(Reservation.start_at)).all()
    return SpaceDetail(
        **space_out(db, space, now, fm).model_dump(), date=day,
        reservations=[DayReservation(
            id=r.id, start_at=r.start_at, end_at=r.end_at, status=r.status, released_at=r.released_at,
            mine=r.user_id == user.id, booker_name=_name(db, r.user_id) if fm else None,
        ) for r in reservations],
    )



@router.post("/spaces", status_code=201, response_model=SpaceOut)
def create_space(body: SpaceIn, user: AppUser = Depends(require_fm), db: Session = Depends(get_db)):
    now = clock.now()
    space = Space(organization=user.organization, **body.model_dump())
    db.add(space)
    booking.save_space(db, space)
    alerts.on_space_available(db, space, now)
    db.commit()
    return space_out(db, space, now, fm=True)


@router.patch("/spaces/{space_id}", response_model=SpaceOut)
def update_space(space_id: UUID, body: SpacePatch, user: AppUser = Depends(require_fm), db: Session = Depends(get_db)):
    """Existing reservations are not touched (spec §4.1); alerts the space starts matching are notified."""
    now = clock.now()
    space = _space(db, space_id, user)
    before = SimpleNamespace(**{field: getattr(space, field) for field in FIELDS})
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(space, field, value)
    booking.save_space(db, space)
    alerts.on_space_available(db, space, now, before)
    db.commit()
    return space_out(db, space, now, fm=True)


@router.delete("/spaces/{space_id}", status_code=204)
def delete_space(space_id: UUID, user: AppUser = Depends(require_fm), db: Session = Depends(get_db)):
    """For good, history included; its box goes back to the company, resealed. 409 SPACE_HAS_BOOKINGS while an active
    reservation has not ended."""
    space = _space(db, space_id, user)
    if db.scalar(select(Reservation.id).where(Reservation.space_id == space.id, Reservation.end_at > clock.now(),
                                              Reservation.status == ReservationStatus.ACTIVE).limit(1)):
        raise HTTPException(status_code=409, detail="SPACE_HAS_BOOKINGS")
    if device_id := db.scalar(select(Device.id).where(Device.space_id == space.id)):
        devices.assign(db, device_id, None, user.organization)
    reservations = select(Reservation.id).where(Reservation.space_id == space.id)
    db.execute(delete(Notification).where(or_(Notification.space_id == space.id,
                                              Notification.reservation_id.in_(reservations))))
    db.execute(delete(AbsenceEpisode).where(AbsenceEpisode.reservation_id.in_(reservations)))
    for model in (Reservation, Observation, SpaceStatus):
        db.execute(delete(model).where(model.space_id == space.id))
    db.delete(space)
    db.commit()


@router.get("/spaces/{space_id}/history", response_model=History)
def history(
    space_id: UUID,
    frm: AwareDatetime = Query(alias="from"),
    to: AwareDatetime = Query(),
    user: AppUser = Depends(require_fm),
    db: Session = Depends(get_db),
):
    """Observations, reservations (any status) and their absence episodes on [from, to[."""
    if frm >= to:
        raise HTTPException(status_code=400, detail="INVALID_PERIOD")
    space = _space(db, space_id, user)
    # ponytail: no pagination (8640 observations a day per space); add it when periods get long
    observations = db.scalars(select(Observation).where(
        Observation.space_id == space.id, Observation.observed_at >= frm, Observation.observed_at < to,
    ).order_by(Observation.observed_at)).all()
    reservations = db.scalars(select(Reservation).where(
        Reservation.space_id == space.id, Reservation.start_at < to, Reservation.end_at > frm,
    ).order_by(Reservation.start_at)).all()
    episodes = db.scalars(select(AbsenceEpisode).where(
        AbsenceEpisode.reservation_id.in_([r.id for r in reservations]),
    ).order_by(AbsenceEpisode.opened_at)).all()
    return History(
        observations=[ObservationOut.model_validate(o) for o in observations],
        reservations=[HistoryReservation(
            id=r.id, start_at=r.start_at, end_at=r.end_at, status=r.status, released_at=r.released_at,
            booker_name=_name(db, r.user_id),
        ) for r in reservations],
        episodes=[EpisodeOut.model_validate(e) for e in episodes],
    )
