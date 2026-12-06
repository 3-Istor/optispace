from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import AwareDatetime
from sqlalchemy.orm import Session

from app import clock
from app.database import get_db
from app.models import AppUser
from app.schemas.calendar import BusySlot, FeedOut, SourceIn, SourceOut
from app.security import member
from app.services import calendar

router = APIRouter(tags=["calendar"])


@router.put("/me/calendar/source", response_model=SourceOut)
def link_source(body: SourceIn, user: AppUser = Depends(member), db: Session = Depends(get_db)):
    now = clock.now()
    sealed = calendar.seal_url(body.url)  # 503 without a key, before any download
    user_id = user.id
    db.rollback()  # no DB connection held while the remote server answers
    busy = calendar.fetch_busy(body.url, now, now + timedelta(days=7), user=user_id)  # raises before anything is stored
    calendar.forget(user_id)
    user.calendar_url, user.calendar_provider = sealed, body.provider
    db.commit()
    return SourceOut(busy_next_7_days=len(busy))


@router.delete("/me/calendar/source", status_code=204)
def unlink_source(user: AppUser = Depends(member), db: Session = Depends(get_db)):
    calendar.forget(user.id)
    user.calendar_url = user.calendar_provider = None
    db.commit()


@router.get("/me/calendar/busy", response_model=list[BusySlot])
def busy(
    start: AwareDatetime = Query(alias="from"), end: AwareDatetime = Query(alias="to"),
    user: AppUser = Depends(member), db: Session = Depends(get_db),
):
    if not start < end <= start + timedelta(days=8):
        raise HTTPException(status_code=422, detail="INVALID_RANGE")
    if user.calendar_url is None:
        return []
    url, user_id = calendar.stored_url(user), user.id
    db.commit()  # keeps a legacy URL sealed; no DB connection held while the remote server answers
    return [BusySlot(start=s, end=e) for s, e in calendar.cached_busy(user_id, url, start, end)]


@router.post("/me/calendar/feed", response_model=FeedOut)
def create_feed(user: AppUser = Depends(member), db: Session = Depends(get_db)):
    return FeedOut(token=calendar.create_feed_token(db, user))


@router.delete("/me/calendar/feed", status_code=204)
def delete_feed(user: AppUser = Depends(member), db: Session = Depends(get_db)):
    user.feed_token_hash = None
    db.commit()


# No auth dependency: calendar apps have no session, the token is the key (see ingress.publicPaths).
@router.get("/calendar.ics")
def feed(token: str = "", db: Session = Depends(get_db)):
    user = calendar.user_for_token(db, token)
    if user is None:
        raise HTTPException(status_code=404, detail="NOT_FOUND")
    return Response(calendar.build_feed(db, user.id, clock.now()), media_type="text/calendar; charset=utf-8")
