from datetime import date

from pydantic import BaseModel, ConfigDict, Field


class SubscriptionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan: str = Field("Standard", min_length=1, max_length=40)
    rooms: int = Field(ge=1)
    room_price_cents: int = Field(3900, ge=0)
    one_off_cents: int = Field(0, ge=0)
    starts_on: date
