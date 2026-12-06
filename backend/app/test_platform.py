"""Contract rules: subscription periods, MRR and cumulative revenue."""
from datetime import date

import pytest
from sqlalchemy import select

from app.errors import DomainError
from app.models import Company, Subscription
from app.schemas.platform import SubscriptionIn
from app.services.platform import add_subscription, delete_subscription, months, mrr_cents, revenue_cents

TODAY = date(2027, 12, 10)


def lines():
    return [
        Subscription(rooms=16, room_price_cents=3900, one_off_cents=304000, starts_on=date(2027, 1, 15), ends_on=date(2027, 5, 31)),
        Subscription(rooms=24, room_price_cents=3900, one_off_cents=152000, starts_on=date(2027, 6, 1), ends_on=None),
    ]


def body(rooms, starts_on):
    return SubscriptionIn(rooms=rooms, starts_on=starts_on)


@pytest.fixture
def acme(db):
    db.add(Company(organization="acme", name="Acme", signed_on=date(2027, 1, 1), renewal_on=None))
    db.commit()


def all_lines(db):
    return db.scalars(select(Subscription).order_by(Subscription.starts_on)).all()


def test_months_ends_with_current():
    m = months(date(2026, 11, 2))
    assert len(m) == 12 and m[0] == "2025-12" and m[-1] == "2026-11"


def test_mrr_counts_line_active_on_last_day():
    assert mrr_cents(lines(), "2027-05", TODAY) == 16 * 3900
    assert mrr_cents(lines(), "2027-06", TODAY) == 24 * 3900
    assert mrr_cents(lines(), "2026-12", TODAY) == 0


def test_revenue_includes_current_month_and_one_offs():
    assert revenue_cents(lines(), TODAY) == 5 * 16 * 3900 + 7 * 24 * 3900 + 456000


def test_add_closes_open_line(db, acme):
    add_subscription(db, "acme", body(16, date(2027, 1, 15)))
    add_subscription(db, "acme", body(24, date(2027, 6, 1)))
    db.commit()
    a, b = all_lines(db)
    assert a.ends_on == date(2027, 5, 31) and b.ends_on is None


def test_add_overlapping_refused(db, acme):
    add_subscription(db, "acme", body(16, date(2027, 1, 15)))
    db.commit()
    with pytest.raises(DomainError) as e:
        add_subscription(db, "acme", body(24, date(2027, 1, 15)))
    assert (e.value.status, e.value.code) == (409, "OVERLAPPING_SUBSCRIPTION")
    assert len(all_lines(db)) == 1


def test_add_without_company_refused(db):
    with pytest.raises(DomainError) as e:
        add_subscription(db, "ghost", body(16, date(2027, 1, 15)))
    assert (e.value.status, e.value.code) == (409, "COMPANY_REQUIRED")


def test_delete_last_reopens_previous(db, acme):
    add_subscription(db, "acme", body(16, date(2027, 1, 15)))
    b = add_subscription(db, "acme", body(24, date(2027, 6, 1)))
    db.commit()
    delete_subscription(db, "acme", b.id)
    db.commit()
    (a,) = all_lines(db)
    assert a.ends_on is None


def test_delete_not_last_refused(db, acme):
    a = add_subscription(db, "acme", body(16, date(2027, 1, 15)))
    add_subscription(db, "acme", body(24, date(2027, 6, 1)))
    db.commit()
    with pytest.raises(DomainError) as e:
        delete_subscription(db, "acme", a.id)
    assert (e.value.status, e.value.code) == (409, "NOT_LAST_SUBSCRIPTION")


def test_delete_only_line(db, acme):
    a = add_subscription(db, "acme", body(16, date(2027, 1, 15)))
    db.commit()
    delete_subscription(db, "acme", a.id)
    db.commit()
    assert all_lines(db) == [] and revenue_cents([], TODAY) == 0
