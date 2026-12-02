from typing import Annotated, Literal

from pydantic import BaseModel, Field

SpaceKind = Literal["meeting_room", "individual_booth"]


class SearchIn(BaseModel):
    text: str = Field(min_length=1, max_length=300)


class SearchCriteria(BaseModel):
    """What the model extracts from the sentence; also its structured-output schema."""

    type: SpaceKind | None
    capacity: int | None
    equipment: list[str]
    date: str | None  # YYYY-MM-DD
    time: str | None  # HH:MM
    duration_min: int | None


class SearchOut(SearchCriteria):
    unmatched: list[str]


class DraftIn(BaseModel):
    image: str = Field(min_length=1, max_length=5_600_000)  # base64 JPEG
    # Equipment names the form already knows.
    equipment: list[Annotated[str, Field(max_length=50)]] = Field(default=[], max_length=50)


class Draft(BaseModel):
    type: SpaceKind
    capacity: int
    equipment: list[str]
    description: str
