from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Profile(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str | None
    display_name: str | None
    phone: str | None
    notify_push: bool
    notify_in_app: bool
    alert_device_offline: bool
    alert_device_sealed: bool


class CalendarState(BaseModel):
    source_provider: str | None
    source_linked: bool
    feed_linked: bool


class MeOut(Profile):
    role: Literal["employee", "facility_manager", "staff"]
    absence_delay_min: int | None  # the company's setting D; None for staff
    calendar: CalendarState
    demo_timing: bool = False  # staging demo: 1-min grid, starts up to 5 min in the past
    can_switch_view: bool = False  # staff account also in a company: may send X-OptiSpace-View: company


class MePatch(BaseModel):
    """Fields left out or null are unchanged; send "" to clear the phone."""

    model_config = ConfigDict(extra="forbid")

    phone: str | None = Field(default=None, max_length=32)
    notify_push: bool | None = None
    notify_in_app: bool | None = None
    alert_device_offline: bool | None = None
    alert_device_sealed: bool | None = None
