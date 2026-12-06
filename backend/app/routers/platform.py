import uuid

from fastapi import APIRouter, Depends, Path
from sqlalchemy.orm import Session

from app import clock
from app.database import get_db
from app.schemas.platform import CompanyDetail, CompanyIn, Contact, Overview, SubscriptionIn
from app.security import require_staff
from app.services import platform

router = APIRouter(prefix="/platform", tags=["platform"], dependencies=[Depends(require_staff)])

Org = Path(pattern=r"^[a-zA-Z0-9._-]+$", max_length=100)


@router.get("/overview", response_model=Overview)
def overview(db: Session = Depends(get_db)):
    return platform.overview(db, clock.now())


@router.get("/companies/{organization}", response_model=CompanyDetail)
def company(organization: str = Org, db: Session = Depends(get_db)):
    return platform.company_detail(db, organization, clock.now())


@router.put("/companies/{organization}", response_model=CompanyDetail)
def put_company(body: CompanyIn, organization: str = Org, db: Session = Depends(get_db)):
    platform.upsert_company(db, organization, body)
    db.commit()
    return platform.company_detail(db, organization, clock.now())


@router.post("/companies/{organization}/subscriptions", response_model=CompanyDetail, status_code=201)
def add_subscription(body: SubscriptionIn, organization: str = Org, db: Session = Depends(get_db)):
    platform.add_subscription(db, organization, body)
    db.commit()
    return platform.company_detail(db, organization, clock.now())


@router.delete("/companies/{organization}/subscriptions/{subscription_id}", response_model=CompanyDetail)
def delete_subscription(subscription_id: uuid.UUID, organization: str = Org, db: Session = Depends(get_db)):
    platform.delete_subscription(db, organization, subscription_id)
    db.commit()
    return platform.company_detail(db, organization, clock.now())


@router.get("/companies/{organization}/contacts", response_model=list[Contact])
def company_contacts(organization: str = Org, db: Session = Depends(get_db)):
    return platform.contacts(db, organization)
