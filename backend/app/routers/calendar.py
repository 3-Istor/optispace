import hashlib
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import AwareDatetime
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.database import get_db
from app.errors import DomainError
from app.models import AppUser
from app.schemas.calendar import BusySlot, FeedOut, SourceIn, SourceOut
from app.security import member
from app.services import calendar

router = APIRouter(tags=["calendar"])


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@router.put("/me/calendar/source", response_model=SourceOut)
def link_source(body: SourceIn, user: AppUser = Depends(member), db: Session = Depends(get_db)):
    now = clock.now()
    busy = calendar.fetch_busy(body.url, now, now + timedelta(days=7))  # raises before anything is stored
    user.calendar_url, user.calendar_provider = body.url, body.provider
    db.commit()
    return SourceOut(busy_next_7_days=len(busy))


@router.delete("/me/calendar/source", status_code=204)
def unlink_source(user: AppUser = Depends(member), db: Session = Depends(get_db)):
    user.calendar_url = user.calendar_provider = None
    db.commit()


@router.get("/me/calendar/busy", response_model=list[BusySlot])
def busy(
    start: AwareDatetime = Query(alias="from"), end: AwareDatetime = Query(alias="to"),
    user: AppUser = Depends(member),
):
    if not start < end <= start + timedelta(days=8):
        raise DomainError(422, "INVALID_RANGE")
    if user.calendar_url is None:
        return []
    return [BusySlot(start=s, end=e) for s, e in calendar.fetch_busy(user.calendar_url, start, end)]


@router.post("/me/calendar/feed", response_model=FeedOut)
def create_feed(user: AppUser = Depends(member), db: Session = Depends(get_db)):
    token = secrets.token_urlsafe(32)
    user.feed_token_hash = _hash(token)  # only the hash is kept: the token is shown once
    db.commit()
    return FeedOut(token=token)


@router.delete("/me/calendar/feed", status_code=204)
def delete_feed(user: AppUser = Depends(member), db: Session = Depends(get_db)):
    user.feed_token_hash = None
    db.commit()


# No auth dependency: calendar apps have no session, the token is the key (see ingress.publicPaths).
@router.get("/calendar.ics")
def feed(token: str = "", db: Session = Depends(get_db)):
    user = db.scalar(select(AppUser).where(AppUser.feed_token_hash == _hash(token))) if token else None
    if user is None:
        raise HTTPException(status_code=404, detail="NOT_FOUND")
    return Response(calendar.build_feed(db, user.id, clock.now()), media_type="text/calendar; charset=utf-8")
