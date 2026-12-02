from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class SourceIn(BaseModel):
    url: str = Field(max_length=2000)
    provider: Literal["outlook", "google", "apple", "other"]


class SourceOut(BaseModel):
    busy_next_7_days: int


class BusySlot(BaseModel):
    start: datetime
    end: datetime


class FeedOut(BaseModel):
    token: str
