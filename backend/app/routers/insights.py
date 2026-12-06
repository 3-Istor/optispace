from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime
from sqlalchemy.orm import Session

from app import clock
from app.database import get_db
from app.models import AppUser
from app.security import member, require_fm
from app.services import booking, company, insights

router = APIRouter(tags=["insights"], dependencies=[Depends(member)])


@router.get("/insights/company")
def read_company_insights(
    frm: AwareDatetime = Query(alias="from"),
    to: AwareDatetime = Query(),
    user: AppUser = Depends(require_fm),
    db: Session = Depends(get_db),
):
    """Every active space of the company, totals, previous period, summary and recommendations.
    400 INVALID_PERIOD (off the minute, from >= to, over 31 Paris days), 400 TOO_MANY_SPACES (over 50)."""
    return company.compute(db, user.organization, frm, to, clock.now())


@router.get("/spaces/{space_id}/insights")
def read_insights(
    space_id: UUID,
    frm: AwareDatetime = Query(alias="from"),
    to: AwareDatetime = Query(),
    user: AppUser = Depends(require_fm),
    db: Session = Depends(get_db),
):
    """IOT-36 §6.2 on the company's opening minutes only (status `closed` when the period has none), plus
    `reserved_empty_min` and `hourly`: one `{start_at, reserved_min, used_min, occupied_min}` per clock hour.
    400 INVALID_PERIOD for bounds off the minute or from >= to."""
    booking.space_in(db, space_id, user.organization)
    return insights.compute(db, space_id, frm, to, clock.now())
