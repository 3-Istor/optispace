"""Contract rules for the staff console: subscription periods, MRR and cumulative revenue."""
import uuid
from calendar import monthrange
from collections import defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import DomainError
from app.models import AppUser, Company, Device, Reservation, Space, SpaceStatus, Subscription
from app.models.enums import Presence, SealState
from app.schemas.platform import CompanyIn, SubscriptionIn
from app.services.notifications import PARIS
from app.services.occupancy import STALE_AFTER

# Risk signals: bookings drop between two consecutive windows, silent devices, no FM seen.
BOOKING_WINDOW = timedelta(days=28)
BOOKING_DROP = 0.30
BOOKING_MIN_PREVIOUS = 20
DEVICE_SILENT = timedelta(hours=24)
FM_UNSEEN = timedelta(days=14)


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


def upsert_company(db: Session, organization: str, body: CompanyIn) -> Company:
    company = db.get(Company, organization)
    if company is None:
        company = Company(organization=organization, **body.model_dump())
        db.add(company)
    else:
        for field, value in body.model_dump().items():
            setattr(company, field, value)
    return company


def _aliases(db: Session) -> set[str]:
    return (set(db.scalars(select(Space.organization))) | set(db.scalars(select(Company.organization)))
            | set(db.scalars(select(AppUser.organization).where(AppUser.organization.is_not(None)))))


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _row(organization, company, lines, devices, statuses, reservations, fms, now) -> dict:
    today = now.astimezone(PARIS).date()
    by_month = [mrr_cents(lines, m, today) for m in months(today)]
    current = next((s for s in lines if s.starts_on <= today and (s.ends_on is None or s.ends_on >= today)), None)
    unsealed = [d for d in devices if d.seal == SealState.UNSEALED]
    fresh = [d for d in unsealed if now - d.last_seen_at < STALE_AFTER]
    occupied = sum(1 for st in statuses if st.occupancy == Presence.PRESENT and now - st.last_observation_at < STALE_AFTER)
    freed = sum((r.end_at - r.released_at).total_seconds() // 60 for r in reservations
                if r.released_at is not None and now - timedelta(days=30) <= r.released_at < now)
    booked = [r for r in reservations if r.cancelled_at is None]
    recent = sum(1 for r in booked if now - BOOKING_WINDOW <= r.start_at < now)
    previous = sum(1 for r in booked if now - 2 * BOOKING_WINDOW <= r.start_at < now - BOOKING_WINDOW)
    silent = sum(1 for d in unsealed if now - d.last_seen_at > DEVICE_SILENT)
    reasons = []
    if previous >= BOOKING_MIN_PREVIOUS and (previous - recent) / previous >= BOOKING_DROP:
        reasons.append(f"Réservations −{round((previous - recent) / previous * 100)} % sur 4 semaines")
    if silent:
        reasons.append(f"{silent} boîtier{'s' if silent > 1 else ''} hors ligne depuis plus de 24 h")
    if company and now - company.created_at > FM_UNSEEN and not any(
        u.last_seen_at and now - u.last_seen_at <= FM_UNSEEN for u in fms
    ):
        reasons.append("Aucun FM connecté depuis plus de 14 jours")
    return {
        "organization": organization,
        "name": company.name if company else organization,
        "complete": company is not None,
        "plan": current.plan if current else None,
        "rooms": current.rooms if current else 0,
        "mrr_cents": by_month[-1],
        "mrr_by_month": by_month,
        "revenue_cents": revenue_cents(lines, today),
        "signed_on": company.signed_on if company else None,
        "renewal_on": company.renewal_on if company else None,
        "price_locked_until": company.price_locked_until if company else None,
        "devices": {"in_service": len(fresh), "offline": len(unsealed) - len(fresh),
                    "sealed": len(devices) - len(unsealed), "occupied_now": occupied},
        "freed_min_30d": int(freed),
        "risk": {"level": ("ok", "watch", "risk")[min(len(reasons), 2)], "reasons": reasons},
    }


def _rows(db: Session, now: datetime, only: str | None = None) -> tuple[list[dict], dict]:
    """The company rows (one alias when `only`) and the raw rows grouped by alias."""
    # ponytail: in-memory grouping, move to SQL aggregates if client count grows past a few hundred
    aliases = sorted({only} if only else _aliases(db))

    def keep(org):
        return only is None or org == only

    spaces = defaultdict(list)
    for s in db.scalars(select(Space)):
        if keep(s.organization):
            spaces[s.organization].append(s)
    org_of = {s.id: org for org, group in spaces.items() for s in group}
    devices, statuses, reservations, fms, lines = (defaultdict(list) for _ in range(5))
    for d in db.scalars(select(Device)):
        if d.space_id in org_of:
            devices[org_of[d.space_id]].append(d)
    for st in db.scalars(select(SpaceStatus)):
        if st.space_id in org_of:
            statuses[org_of[st.space_id]].append(st)
    for r in db.scalars(select(Reservation).where(Reservation.start_at >= now - timedelta(weeks=13))):
        if r.space_id in org_of:
            reservations[org_of[r.space_id]].append(r)
    for u in db.scalars(select(AppUser).where(AppUser.is_fm.is_(True), AppUser.organization.is_not(None))):
        if keep(u.organization):
            fms[u.organization].append(u)
    for line in db.scalars(select(Subscription).order_by(Subscription.starts_on)):
        if keep(line.organization):
            lines[line.organization].append(line)
    companies = {c.organization: c for c in db.scalars(select(Company)) if keep(c.organization)}
    rows = [_row(o, companies.get(o), lines[o], devices[o], statuses[o], reservations[o], fms[o], now) for o in aliases]
    return rows, {"spaces": spaces, "devices": devices, "reservations": reservations, "lines": lines, "companies": companies}


def overview(db: Session, now: datetime) -> dict:
    db.flush()
    today = now.astimezone(PARIS).date()
    rows, groups = _rows(db, now)
    rows.sort(key=lambda r: (-r["revenue_cents"], r["organization"]))
    horizon = today + timedelta(days=365)
    deadlines = []
    for r in rows:
        company, lines = groups["companies"].get(r["organization"]), groups["lines"][r["organization"]]
        if company is None:
            continue
        dates = [("renewal", company.renewal_on), ("price_lock", company.price_locked_until),
                 ("subscription_end", lines[-1].ends_on if lines else None)]
        deadlines += [{"organization": r["organization"], "name": r["name"], "kind": k, "on": d}
                      for k, d in dates if d is not None and today <= d <= horizon]
    deadlines.sort(key=lambda d: d["on"])
    devices = [r["devices"] for r in rows]
    return {
        "months": months(today),
        "totals": {
            "mrr_cents": sum(r["mrr_cents"] for r in rows),
            "clients": len(rows),
            "devices_in_service": sum(d["in_service"] for d in devices),
            "devices_total": sum(d["in_service"] + d["offline"] + d["sealed"] for d in devices),
            "occupied_now": sum(d["occupied_now"] for d in devices),
            "freed_min_30d": sum(r["freed_min_30d"] for r in rows),
        },
        "companies": rows,
        "deadlines": deadlines,
    }


def company_detail(db: Session, organization: str, now: datetime) -> dict:
    db.flush()
    if organization not in _aliases(db):
        raise DomainError(404, "COMPANY_NOT_FOUND")
    (row,), groups = _rows(db, now, only=organization)
    this_monday = _monday(now.astimezone(PARIS).date())
    counts = {this_monday - timedelta(weeks=i): 0 for i in range(11, -1, -1)}
    for r in groups["reservations"][organization]:
        week = _monday(r.start_at.astimezone(PARIS).date())
        if r.cancelled_at is None and week in counts:
            counts[week] += 1
    device_of = {d.space_id: d for d in groups["devices"][organization]}
    spaces = []
    for s in sorted(groups["spaces"][organization], key=lambda s: s.code):
        d = device_of.get(s.id)
        state = ("no_device" if d is None else "sealed" if d.seal == SealState.SEALED
                 else "in_service" if now - d.last_seen_at < STALE_AFTER else "offline")
        spaces.append({"code": s.code, "type": s.type, "floor": s.floor, "state": state,
                       "last_seen_at": d.last_seen_at if d else None})
    return {**row, "subscriptions": groups["lines"][organization],
            "bookings_by_week": [{"week_start": w, "count": c} for w, c in counts.items()], "spaces": spaces}


def contacts(db: Session, organization: str) -> list[dict]:
    if organization not in _aliases(db):
        raise DomainError(404, "COMPANY_NOT_FOUND")
    fms = db.scalars(select(AppUser).where(AppUser.organization == organization, AppUser.is_fm.is_(True))
                     .order_by(AppUser.display_name, AppUser.email))
    return [{"name": u.display_name, "email": u.email, "phone": u.phone, "last_seen_at": u.last_seen_at} for u in fms]
