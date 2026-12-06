from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AppUser
from app.schemas.ai import (AskIn, AskOut, ConversationOut, ConversationSummary, Draft, DraftIn, SearchIn,
                           SearchOut)
from app.security import member, require_fm
from app.services import ai, assistant

router = APIRouter(prefix="/ai", tags=["ai"])


@router.post("/search", response_model=SearchOut)
def search(body: SearchIn, db: Session = Depends(get_db), user: AppUser = Depends(member)):
    return ai.search(db, user.organization, body.text)


@router.post("/space-draft", response_model=Draft)
def space_draft(body: DraftIn, user: AppUser = Depends(require_fm)):
    return ai.space_draft(body.image, body.equipment)


@router.post("/ask", response_model=AskOut)
def ask(body: AskIn, db: Session = Depends(get_db), user: AppUser = Depends(require_fm)):
    return assistant.ask(db, user, body.conversation_id, body.question)


@router.get("/conversations", response_model=list[ConversationSummary])
def conversations(db: Session = Depends(get_db), user: AppUser = Depends(require_fm)):
    return assistant.conversations(db, user)


@router.get("/conversations/{conversation_id}", response_model=ConversationOut)
def conversation(conversation_id: UUID, db: Session = Depends(get_db), user: AppUser = Depends(require_fm)):
    return assistant.conversation(db, user, conversation_id)
