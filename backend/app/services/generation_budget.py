"""Database-backed, expiring generation leases shared by every process/pod."""
from contextlib import contextmanager
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import case, or_, update
from sqlalchemy.exc import IntegrityError

from app import clock
from app.config import get_settings
from app.errors import DomainError
from app.models import GenerationBudget


@contextmanager
def slot(db, organization, *, count_attempt=True):
    now, config = clock.now(), get_settings()
    if db.get(GenerationBudget, organization) is None:
        db.add(GenerationBudget(organization=organization, window_started_at=now, attempts=0))
        try:
            db.commit()
        except IntegrityError:
            # A concurrent request created the same company's budget first.
            db.rollback()
    token = uuid4()
    expired_window = GenerationBudget.window_started_at <= now - timedelta(hours=1)
    conditions = [GenerationBudget.organization == organization,
                  or_(GenerationBudget.lease_until.is_(None), GenerationBudget.lease_until <= now)]
    if count_attempt:
        conditions.append(or_(expired_window, GenerationBudget.attempts < config.generation_max_per_hour))
    result = db.execute(update(GenerationBudget).where(*conditions).values(
        window_started_at=case((expired_window, now), else_=GenerationBudget.window_started_at),
        attempts=case((expired_window, int(count_attempt)), else_=GenerationBudget.attempts + int(count_attempt)),
        lease_token=token, lease_until=now + timedelta(seconds=config.generation_lease_seconds),
    ).execution_options(synchronize_session=False))
    acquired = result.rowcount == 1
    db.commit()
    if not acquired:
        db.expire_all()
        budget = db.get(GenerationBudget, organization)
        if budget.lease_until and budget.lease_until > now:
            raise DomainError(409, "GENERATION_BUSY")
        raise DomainError(429, "GENERATION_LIMIT_REACHED")
    try:
        yield
    finally:
        # Also recovers a session whose generation/save failed; never clear a successor's lease.
        db.rollback()
        db.execute(update(GenerationBudget).where(GenerationBudget.organization == organization,
                   GenerationBudget.lease_token == token).values(lease_until=None, lease_token=None))
        db.commit()
