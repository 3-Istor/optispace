from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import AppUser
from app.schemas.me import CalendarState, MeOut, MePatch, Profile
from app.security import acting_claims, get_app_user
from app.services import settings

router = APIRouter(tags=["me"])


def _out(db: Session, user: AppUser, claims: dict) -> MeOut:
    if user.organization is None:
        role, delay = "staff", None
    else:
        role, delay = "facility_manager" if user.is_fm else "employee", settings.get(db, user.organization).absence_delay_min
    return MeOut(**Profile.model_validate(user).model_dump(), role=role, absence_delay_min=delay,
                 calendar=CalendarState(source_provider=user.calendar_provider, source_linked=user.calendar_url is not None,
                                        feed_linked=user.feed_token_hash is not None),
                 can_switch_view=claims.get("can_switch_view", False), demo_timing=get_settings().demo_timing)


@router.get("/me", response_model=MeOut)
def read_me(user: AppUser = Depends(get_app_user), db: Session = Depends(get_db), claims: dict = Depends(acting_claims)):
    return _out(db, user, claims)


@router.patch("/me", response_model=MeOut)
def update_me(
    body: MePatch,
    user: AppUser = Depends(get_app_user),
    db: Session = Depends(get_db),
    claims: dict = Depends(acting_claims),
):
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(user, field, value)
    db.commit()
    return _out(db, user, claims)
