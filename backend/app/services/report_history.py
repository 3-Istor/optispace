"""Immutable report snapshots and an append-only, tenant-scoped review journal."""
import copy
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.errors import DomainError
from app.models import AppUser, ReportDecision, UsageReport
from app.schemas.report_history import DecisionInput


def save(db: Session, user: AppUser, snapshot: dict, pdf: bytes):
    db.add(UsageReport(id=UUID(snapshot["report_id"]), organization=user.organization,
                       created_by=user.id, created_at=clock.now(), snapshot=copy.deepcopy(snapshot), pdf=pdf))
    db.commit()


def report_in(db: Session, user: AppUser, report_id: UUID):
    report = db.scalar(select(UsageReport).where(UsageReport.id == report_id,
                                               UsageReport.organization == user.organization))
    if report is None:
        raise DomainError(404, "REPORT_NOT_FOUND")
    return report


def list_reports(db: Session, user: AppUser, limit: int, offset: int):
    # PDFs stay out of the paginated list and are fetched only on download.
    rows = db.execute(select(UsageReport.id, UsageReport.created_at, UsageReport.snapshot).where(
        UsageReport.organization == user.organization).order_by(
        UsageReport.created_at.desc(), UsageReport.id.desc()).offset(offset).limit(limit + 1)).all()
    return {"items": [dict(id=str(row.id), created_at=row.created_at.isoformat(), period=row.snapshot["period"],
                           room_count=len(row.snapshot["rooms"]), provider_status=row.snapshot["summary"]["provider_status"])
                      for row in rows[:limit]], "has_more": len(rows) > limit}


def decisions(db: Session, report_id: UUID):
    rows = db.scalars(select(ReportDecision).where(ReportDecision.report_id == report_id).order_by(
        ReportDecision.id.desc()).limit(200)).all()
    return [dict(id=row.id, action_id=row.action_id, status=row.status, note=row.note,
                 author=row.author_name, created_at=row.created_at.isoformat()) for row in rows]


def read(db: Session, user: AppUser, report_id: UUID):
    report = report_in(db, user, report_id)
    result = copy.deepcopy(report.snapshot)
    result["decision_history"] = decisions(db, report.id)
    return result


def record_decision(db: Session, user: AppUser, report_id: UUID, data: DecisionInput):
    report = report_in(db, user, report_id)
    allowed = {action["id"] for action in report.snapshot["eligible_actions"]}
    if data.action_id not in allowed:
        raise DomainError(400, "INVALID_REPORT_ACTION")
    db.add(ReportDecision(report_id=report.id, action_id=data.action_id, status=data.status, note=data.note,
                          author_id=user.id, author_name=user.display_name or "Facility Manager", created_at=clock.now()))
    db.commit()
    return decisions(db, report.id)
