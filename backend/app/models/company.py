import uuid
from datetime import date, datetime

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app import clock
from app.database import Base


class Company(Base):
    __tablename__ = "company"

    # The Keycloak organization alias.
    organization: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    signed_on: Mapped[date]
    renewal_on: Mapped[date | None]
    price_locked_until: Mapped[date] = mapped_column(default=date(2028, 12, 31))
    created_at: Mapped[datetime] = mapped_column(default=lambda: clock.now())


class Subscription(Base):
    __tablename__ = "subscription"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization: Mapped[str] = mapped_column(ForeignKey("company.organization"), index=True)
    plan: Mapped[str] = mapped_column(default="Standard")
    rooms: Mapped[int]
    room_price_cents: Mapped[int] = mapped_column(default=3900)
    # Devices and installation, billed at the start of the line.
    one_off_cents: Mapped[int] = mapped_column(default=0)
    starts_on: Mapped[date]
    ends_on: Mapped[date | None]
