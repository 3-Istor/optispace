import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import SpaceType


class SubscriptionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan: str = Field("Standard", min_length=1, max_length=40)
    rooms: int = Field(ge=1)
    room_price_cents: int = Field(3900, ge=0)
    one_off_cents: int = Field(0, ge=0)
    starts_on: date


class CompanyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    signed_on: date
    renewal_on: date | None = None
    price_locked_until: date = date(2028, 12, 31)


class Devices(BaseModel):
    in_service: int
    offline: int
    sealed: int
    occupied_now: int


class Risk(BaseModel):
    level: Literal["ok", "watch", "risk"]
    reasons: list[str]


class CompanyRow(BaseModel):
    organization: str
    name: str
    complete: bool
    plan: str | None
    rooms: int
    mrr_cents: int
    mrr_by_month: list[int]
    revenue_cents: int
    signed_on: date | None
    renewal_on: date | None
    price_locked_until: date | None
    devices: Devices
    freed_min_30d: int
    risk: Risk


class Totals(BaseModel):
    mrr_cents: int
    clients: int
    devices_in_service: int
    devices_total: int
    occupied_now: int
    freed_min_30d: int


class Deadline(BaseModel):
    organization: str
    name: str
    kind: Literal["renewal", "price_lock", "subscription_end"]
    on: date


class Overview(BaseModel):
    months: list[str]
    totals: Totals
    companies: list[CompanyRow]
    deadlines: list[Deadline]


class SubscriptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    plan: str
    rooms: int
    room_price_cents: int
    one_off_cents: int
    starts_on: date
    ends_on: date | None


class WeekCount(BaseModel):
    week_start: date
    count: int


class SpaceRow(BaseModel):
    code: str
    type: SpaceType
    floor: int
    state: Literal["in_service", "offline", "sealed", "no_device"]
    last_seen_at: datetime | None


class CompanyDetail(CompanyRow):
    subscriptions: list[SubscriptionOut]
    bookings_by_week: list[WeekCount]
    spaces: list[SpaceRow]


class Contact(BaseModel):
    name: str | None
    email: str | None
    phone: str | None
    last_seen_at: datetime | None
