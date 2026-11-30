from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime
from sqlalchemy.orm import Session

from app import clock
from app.database import get_db
from app.models import AppUser
from app.security import member, require_fm
from app.services import booking, generation_budget, insights, reports

router = APIRouter(tags=["insights"], dependencies=[Depends(member)])


@router.get("/spaces/{space_id}/insights")
def read_insights(
    space_id: UUID,
    frm: AwareDatetime = Query(alias="from"),
    to: AwareDatetime = Query(),
    user: AppUser = Depends(require_fm),
    db: Session = Depends(get_db),
):
    """IOT-36 §6.2 as is, plus `hourly`: one `{start_at, reserved_min, used_min}` per clock hour of the
    period (minutes initially reserved, minutes occupied during a reservation), for the dashboard chart.
    400 INVALID_PERIOD for bounds off the minute or from >= to."""
    booking.space_in(db, space_id, user.organization)
    return insights.compute(db, space_id, frm, to, clock.now())


@router.post("/spaces/{space_id}/insights/summary")
def generate_summary(
    space_id: UUID,
    frm: AwareDatetime = Query(alias="from"),
    to: AwareDatetime = Query(),
    user: AppUser = Depends(require_fm),
    db: Session = Depends(get_db),
):
    """Generate a summary for the selected space and period on demand."""
    booking.space_in(db, space_id, user.organization)
    with generation_budget.slot(db, user.organization):
        return insights.compute(db, space_id, frm, to, clock.now(), assist_summary=True)


@router.get("/spaces/{space_id}/insights/analysis")
def read_room_analysis(
    space_id: UUID,
    frm: AwareDatetime = Query(alias="from"),
    to: AwareDatetime = Query(),
    start_hour: int = Query(default=9, ge=0, le=23),
    end_hour: int = Query(default=18, ge=1, le=24),
    weekdays_only: bool = True,
    user: AppUser = Depends(require_fm),
    db: Session = Depends(get_db),
):
    """Read scheduled usage facts and rule priorities, without AI, PDF or a generation quota."""
    space = booking.space_in(db, space_id, user.organization)
    return reports.compute(db, user.organization, frm, to, clock.now(), start_hour, end_hour,
                           weekdays_only, assist_analysis=False, single_space=space)


@router.post("/spaces/{space_id}/insights/analysis")
def generate_room_analysis(
    space_id: UUID,
    frm: AwareDatetime = Query(alias="from"),
    to: AwareDatetime = Query(),
    start_hour: int = Query(default=9, ge=0, le=23),
    end_hour: int = Query(default=18, ge=1, le=24),
    weekdays_only: bool = True,
    user: AppUser = Depends(require_fm),
    db: Session = Depends(get_db),
):
    """Explain a room's eligible priorities; never render a PDF or execute an action."""
    space = booking.space_in(db, space_id, user.organization)
    with generation_budget.slot(db, user.organization):
        return reports.compute(db, user.organization, frm, to, clock.now(), start_hour, end_hour,
                               weekdays_only, single_space=space)
