from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AppUser
from app.schemas.ai import Draft, DraftIn, SearchIn, SearchOut
from app.security import member, require_fm
from app.services import ai

router = APIRouter(prefix="/ai", tags=["ai"])


@router.post("/search", response_model=SearchOut)
def search(body: SearchIn, db: Session = Depends(get_db), user: AppUser = Depends(member)):
    return ai.search(db, user.organization, body.text)


@router.post("/space-draft", response_model=Draft)
def space_draft(body: DraftIn, user: AppUser = Depends(require_fm)):
    return ai.space_draft(body.image, body.equipment)
