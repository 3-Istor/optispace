"""Contract rules for the staff console: subscription periods, MRR and cumulative revenue."""
import uuid
from calendar import monthrange
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import DomainError
from app.models import Company, Subscription
from app.schemas.platform import SubscriptionIn


def months(today: date, n: int = 12) -> list[str]:
    """The n months ending with today's, oldest first, as YYYY-MM."""
    index = today.year * 12 + today.month - 1
    return [f"{i // 12}-{i % 12 + 1:02d}" for i in range(index - n + 1, index + 1)]


def mrr_cents(lines: list[Subscription], month: str, today: date) -> int:
    # ponytail: no prorata, a line counts for the whole month it is active on its last day; prorate if real billing arrives
    year, mon = map(int, month.split("-"))
    day = today if (year, mon) == (today.year, today.month) else date(year, mon, monthrange(year, mon)[1])
    return sum(s.rooms * s.room_price_cents for s in lines if s.starts_on <= day and (s.ends_on is None or s.ends_on >= day))


def revenue_cents(lines: list[Subscription], today: date) -> int:
    if not lines:
        return 0
    first = min(s.starts_on for s in lines)
    start, end = first.year * 12 + first.month - 1, today.year * 12 + today.month - 1
    recurring = sum(mrr_cents(lines, f"{i // 12}-{i % 12 + 1:02d}", today) for i in range(start, end + 1))
    return recurring + sum(s.one_off_cents for s in lines if s.starts_on <= today)


def _lines(db: Session, organization: str) -> list[Subscription]:
    db.flush()  # sessions here do not autoflush
    return list(db.scalars(select(Subscription).where(Subscription.organization == organization).order_by(Subscription.starts_on)))


def add_subscription(db: Session, organization: str, body: SubscriptionIn) -> Subscription:
    if db.get(Company, organization) is None:
        raise DomainError(409, "COMPANY_REQUIRED")
    existing = _lines(db, organization)
    if existing and body.starts_on <= existing[-1].starts_on:
        raise DomainError(409, "OVERLAPPING_SUBSCRIPTION")
    if existing and existing[-1].ends_on is None:
        existing[-1].ends_on = body.starts_on - timedelta(days=1)
    line = Subscription(organization=organization, **body.model_dump())
    db.add(line)
    return line


def delete_subscription(db: Session, organization: str, subscription_id: uuid.UUID) -> None:
    existing = _lines(db, organization)
    line = next((s for s in existing if s.id == subscription_id), None)
    if line is None:
        raise DomainError(404, "SUBSCRIPTION_NOT_FOUND")
    if line is not existing[-1]:
        raise DomainError(409, "NOT_LAST_SUBSCRIPTION")
    if len(existing) > 1 and existing[-2].ends_on == line.starts_on - timedelta(days=1):
        existing[-2].ends_on = None
    db.delete(line)
