import base64
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import AwareDatetime
from sqlalchemy.orm import Session

from app import clock
from app.database import get_db
from app.models import AppUser
from app.security import require_fm
from app.schemas.report_history import DecisionInput
from app.services import generation_budget, report_history, report_pdf, reports

router = APIRouter(tags=["reports"])


@router.get("/reports/usage")
def read_usage_overview(
    frm: AwareDatetime = Query(alias="from"),
    to: AwareDatetime = Query(),
    start_hour: int = Query(default=9, ge=0, le=23),
    end_hour: int = Query(default=18, ge=1, le=24),
    weekdays_only: bool = True,
    space_id: list[UUID] | None = Query(default=None),
    user: AppUser = Depends(require_fm),
    db: Session = Depends(get_db),
):
    """Read the same measured facts without contacting AI or rendering a PDF."""
    return reports.compute(db, user.organization, frm, to, clock.now(), start_hour, end_hour,
                           weekdays_only, space_id, assist_analysis=False)


@router.post("/reports/usage")
def generate_usage_report(
    frm: AwareDatetime = Query(alias="from"),
    to: AwareDatetime = Query(),
    start_hour: int = Query(default=9, ge=0, le=23),
    end_hour: int = Query(default=18, ge=1, le=24),
    weekdays_only: bool = True,
    space_id: list[UUID] | None = Query(default=None),
    user: AppUser = Depends(require_fm),
    db: Session = Depends(get_db),
):
    """A manual generation returns facts and a PDF of that same immutable response snapshot."""
    with generation_budget.slot(db, user.organization):
        result = reports.compute(db, user.organization, frm, to, clock.now(), start_hour, end_hour, weekdays_only, space_id)
        result["report_id"] = str(uuid4())
        pdf = report_pdf.render(result)
        report_history.save(db, user, result, pdf)
        result["pdf_base64"] = base64.b64encode(pdf).decode("ascii")
        return result


@router.get("/reports/history")
def list_usage_reports(response: Response, limit: int = Query(default=10, ge=1, le=50), offset: int = Query(default=0, ge=0),
                       user: AppUser = Depends(require_fm), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    return report_history.list_reports(db, user, limit, offset)


@router.get("/reports/history/{report_id}")
def read_usage_report(report_id: UUID, response: Response, user: AppUser = Depends(require_fm), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    return report_history.read(db, user, report_id)


@router.get("/reports/history/{report_id}/pdf")
def download_usage_report(report_id: UUID, user: AppUser = Depends(require_fm), db: Session = Depends(get_db)):
    report = report_history.report_in(db, user, report_id)
    return Response(report.pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="OptiSpace-{report.id}.pdf"', "Cache-Control": "private, no-store"})


@router.post("/reports/history/{report_id}/decisions", status_code=201)
def add_report_decision(report_id: UUID, data: DecisionInput, user: AppUser = Depends(require_fm),
                        db: Session = Depends(get_db)):
    return report_history.record_decision(db, user, report_id, data)
