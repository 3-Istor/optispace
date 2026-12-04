from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field


def _distinct(v: str) -> str:
    if len(set(v)) != len(v):
        raise ValueError("duplicate day")
    return v


Hour = Annotated[int, Field(ge=0, le=24)]
Days = Annotated[str, Field(pattern=r"^[1-7]{1,7}$"), AfterValidator(_distinct)]


class SettingsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    absence_delay_min: int
    booth_min_min: int
    booth_max_min: int
    meeting_min_min: int
    meeting_max_min: int
    open_hour: int
    close_hour: int
    open_days: str


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    absence_delay_min: int | None = None
    booth_min_min: int | None = None
    booth_max_min: int | None = None
    meeting_min_min: int | None = None
    meeting_max_min: int | None = None
    open_hour: Hour | None = None
    close_hour: Hour | None = None
    open_days: Days | None = None
