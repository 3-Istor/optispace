"""Contract rules: subscription periods, MRR and cumulative revenue."""
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.errors import DomainError
from app.models import Company, Device, Reservation, Subscription
from app.models.enums import Presence, SealState
from app.schemas.platform import SubscriptionIn
from app.testkit import assert_no_space_name, at, book, make_space, make_user, observe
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


# --- API ---

@pytest.fixture
def staff(claims):
    claims.update(groups=["project-admins"], organization=[])


def put_company(client, org="demo-a", **body):
    return client.put(f"/api/v1/platform/companies/{org}", json={"name": "Démo A", "signed_on": "2026-01-01", **body})


def overview_row(client, org="demo-a"):
    rows = client.get("/api/v1/platform/overview").json()["companies"]
    return next(r for r in rows if r["organization"] == org)


def test_platform_is_staff_only(client, claims):
    assert client.get("/api/v1/platform/overview").status_code == 403
    claims["groups"] = ["facility-managers"]
    assert client.get("/api/v1/platform/overview").status_code == 403
    claims.update(groups=["project-admins"], organization=["demo-a"])
    assert client.get("/api/v1/platform/overview", headers={"X-OptiSpace-View": "company"}).status_code == 403
    assert client.get("/api/v1/platform/overview").status_code == 200


def test_overview_lists_every_alias(client, db, staff):
    make_user(db, "g1", organization="ghost-co")
    row = overview_row(client, "ghost-co")
    assert (row["complete"], row["mrr_cents"], row["name"]) == (False, 0, "ghost-co")
    assert len(row["mrr_by_month"]) == 12
    assert client.get("/api/v1/platform/companies/ghost-co").status_code == 200
    assert client.get("/api/v1/platform/companies/ghost-co/contacts").status_code == 200
    assert client.get("/api/v1/platform/companies/nobody").json() == {"detail": "COMPANY_NOT_FOUND"}
    assert client.get("/api/v1/platform/companies/acme.fr").json() == {"detail": "COMPANY_NOT_FOUND"}


def test_put_then_subscriptions_flow(client, staff):
    assert put_company(client).status_code == 200
    url = "/api/v1/platform/companies/demo-a/subscriptions"
    first = client.post(url, json={"rooms": 10, "starts_on": "2026-01-01"})
    assert first.status_code == 201
    assert client.post(url, json={"rooms": 12, "starts_on": "2026-06-01"}).status_code == 201
    assert overview_row(client)["mrr_cents"] == 12 * 3900
    first_id = first.json()["subscriptions"][0]["id"]
    gone = client.delete(f"{url}/{first_id}")
    assert (gone.status_code, gone.json()) == (409, {"detail": "NOT_LAST_SUBSCRIPTION"})


def test_device_states_and_occupied(client, db, frozen_clock, staff):
    now = frozen_clock.now
    fresh, stale, sealed = (make_space(db, name=n) for n in ("a", "b", "c"))
    for space, seen, seal in ((fresh, now, SealState.UNSEALED), (stale, now - timedelta(minutes=5), SealState.UNSEALED),
                              (sealed, now, SealState.SEALED)):
        device = db.query(Device).filter_by(space_id=space.id).one()
        device.last_seen_at, device.seal = seen, seal
    db.commit()
    observe(db, fresh, Presence.PRESENT, now)
    observe(db, stale, Presence.PRESENT, now - timedelta(minutes=5))  # stale observation: not occupied
    book(db, fresh, at("10:00"), at("11:00"))
    devices = overview_row(client)["devices"]
    assert devices == {"in_service": 1, "offline": 1, "sealed": 1, "occupied_now": 1}
    weeks = client.get("/api/v1/platform/companies/demo-a").json()["bookings_by_week"]
    assert len(weeks) == 12 and all(date.fromisoformat(w["week_start"]).weekday() == 0 for w in weeks)
    assert weeks == sorted(weeks, key=lambda w: w["week_start"]) and weeks[-1] == {"week_start": "2026-11-02", "count": 1}
    states = {s["code"]: s["state"] for s in client.get("/api/v1/platform/companies/demo-a").json()["spaces"]}
    assert sorted(states.values()) == ["in_service", "offline", "sealed"]


def test_risk_levels(client, db, frozen_clock, staff):
    now = frozen_clock.now
    space = make_space(db)
    db.query(Device).one().last_seen_at = now - timedelta(hours=25)
    db.commit()
    for d in range(30, 50):
        book(db, space, now - timedelta(days=d), now - timedelta(days=d) + timedelta(hours=1))
    for d in range(1, 11):
        book(db, space, now - timedelta(days=d), now - timedelta(days=d) + timedelta(hours=1))
    risk = overview_row(client)["risk"]
    assert risk == {"level": "risk", "reasons": [
        "Réservations −50 % sur 4 semaines", "1 boîtier hors ligne depuis plus de 24 h"]}
    db.add(Company(organization="demo-a", name="A", signed_on=date(2026, 1, 1), created_at=now - timedelta(days=15)))
    db.commit()
    assert "Aucun FM connecté depuis plus de 14 jours" in overview_row(client)["risk"]["reasons"]
    db.query(Company).one().created_at = now - timedelta(days=1)
    db.commit()
    assert "Aucun FM connecté depuis plus de 14 jours" not in overview_row(client)["risk"]["reasons"]


def test_freed_minutes(client, db, frozen_clock, staff):
    space = make_space(db)
    book(db, space, at("10:00", 1), at("11:00", 1), released_at=at("10:15", 1))
    assert overview_row(client)["freed_min_30d"] == 45


def test_contacts_are_fms_only(client, db, staff):
    make_user(db, "emp")
    make_user(db, "fm", is_fm=True, email="fm@a.fr", phone="0102", display_name="Fée")
    contacts = client.get("/api/v1/platform/companies/demo-a/contacts").json()
    assert contacts == [{"name": "Fée", "email": "fm@a.fr", "phone": "0102", "last_seen_at": None}]


def test_platform_never_returns_space_names(client, db, staff):
    make_space(db, name="Atlas Confidentiel")
    make_user(db, "fm", is_fm=True)
    put_company(client)
    for url in ("overview", "companies/demo-a", "companies/demo-a/contacts"):
        assert_no_space_name(client.get(f"/api/v1/platform/{url}").json(), "Atlas Confidentiel")


def test_deadlines_include_subscription_end(client, frozen_clock, staff):
    put_company(client, renewal_on="2027-03-01", price_locked_until="2027-06-01")
    url = "/api/v1/platform/companies/demo-a/subscriptions"
    client.post(url, json={"rooms": 10, "starts_on": "2026-01-01"})
    client.post(url, json={"rooms": 12, "starts_on": "2027-01-01"})
    deadlines = client.get("/api/v1/platform/overview").json()["deadlines"]
    assert [(d["kind"], d["on"]) for d in deadlines] == [
        ("subscription_end", "2026-12-31"), ("renewal", "2027-03-01"), ("price_lock", "2027-06-01")]
