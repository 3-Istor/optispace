import uuid
from datetime import datetime

from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class GenerationBudget(Base):
    __tablename__ = "generation_budget"

    organization: Mapped[str] = mapped_column(primary_key=True)
    window_started_at: Mapped[datetime]
    attempts: Mapped[int]
    lease_until: Mapped[datetime | None]
    lease_token: Mapped[uuid.UUID | None]
