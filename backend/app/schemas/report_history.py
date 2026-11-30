from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    action_id: str = Field(min_length=1, max_length=100)
    status: Literal["retained", "dismissed", "pending"]
    note: str = Field(min_length=3, max_length=1000)
