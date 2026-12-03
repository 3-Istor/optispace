from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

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


class AskIn(BaseModel):
    conversation_id: UUID | None = None
    question: str = Field(min_length=1, max_length=500)


class Source(BaseModel):
    model_config = ConfigDict(extra="allow")  # shape depends on the tool
    tool: str


class AskOut(BaseModel):
    conversation_id: UUID
    answer: str
    sources: list[Source]
    remaining: int


class ConversationSummary(BaseModel):
    id: UUID
    first_question: str = Field(validation_alias="question")
    created_at: datetime
    turns: int
    remaining: int


class TurnOut(BaseModel):
    question: str
    answer: str
    sources: list[Source]
    created_at: datetime


class ConversationOut(BaseModel):
    id: UUID
    created_at: datetime
    remaining: int
    turns: list[TurnOut]
