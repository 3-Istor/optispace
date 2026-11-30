import uuid
from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Index, LargeBinary
from sqlalchemy.orm import Mapped, mapped_column

from app import clock
from app.database import Base


class UsageReport(Base):
    __tablename__ = "usage_report"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization: Mapped[str]
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(default=lambda: clock.now())
    snapshot: Mapped[dict] = mapped_column(JSON)
    pdf: Mapped[bytes] = mapped_column(LargeBinary)

    __table_args__ = (Index("ix_usage_report_org_created", "organization", "created_at", "id"),)


class ReportDecision(Base):
    __tablename__ = "report_decision"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    report_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("usage_report.id"))
    action_id: Mapped[str]
    status: Mapped[str]
    note: Mapped[str]
    author_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    author_name: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(default=lambda: clock.now())

    __table_args__ = (Index("ix_report_decision_report_id", "report_id", "id"),)
