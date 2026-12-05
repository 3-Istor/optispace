"""Read-only tools the FM assistant may call. The organization comes from the caller, never from the model's args."""
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import DomainError
from app.models import Space
from app.services import booking, company, insights
from app.services.insights import _rate
from app.services.notifications import PARIS

MAX_DAYS = 93
MAX_RECOMMENDATIONS = 8
DURATIONS = ("occupied_reserved_min", "occupied_unreserved_min", "reserved_empty_min", "released_min")
COLUMNS = ["id", "name", "type", *DURATIONS, "reserved_initial_min", "observed_min", "unknown_min", "used_pct",
           "no_show_count", "reliable", *(f"prev_{k}" for k in (*DURATIONS, "observed_min"))]


def _round(value):
    """Floats to 1 decimal, recursively."""
    if isinstance(value, float):
        return round(value, 1)
    if isinstance(value, list):
        return [_round(v) for v in value]
    if isinstance(value, dict):
        return {k: _round(v) for k, v in value.items()}
    return value


def _row(s: dict) -> list:
    k, p = s["kpis"], s["previous"]
    return _round([s["id"], s["name"], s["type"], *(k[d] for d in DURATIONS), k["reserved_initial_min"],
                   k["observed_min"], k["unknown_min"], k["used_pct"], k["no_show_count"], s["reliable"],
                   *(p[d] for d in (*DURATIONS, "observed_min"))])
_DATES = {"from_date": {"type": "string", "description": "First day, YYYY-MM-DD, inclusive, Paris time"},
          "to_date": {"type": "string", "description": "Last day, YYYY-MM-DD, inclusive, Paris time"}}

TOOLS = [
    {"name": "list_spaces",
     "description": "Active spaces of the company: id, name, type, capacity, floor, equipment.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "company_insights",
     "description": "Occupancy figures of the whole company over a period (max 93 days, dates YYYY-MM-DD, Paris, "
                    "inclusive): totals, previous period, one table row per space (columns/rows, prev_ = previous period, "
                    "cut at the same point as the current one), summary and the top 8 recommendations. "
                    "Durations are in minutes.",
     "input_schema": {"type": "object", "properties": _DATES, "required": ["from_date", "to_date"]}},
    {"name": "space_insights",
     "description": "Occupancy figures of one space over a period (max 93 days, dates YYYY-MM-DD, Paris, inclusive): "
                    "KPIs and minutes per hour of the day (Paris hour) summed over the period.",
     "input_schema": {"type": "object", "properties": {"space_id": {"type": "string", "description": "UUID from list_spaces"},
                                                       **_DATES}, "required": ["space_id", "from_date", "to_date"]}},
]


def _period(args: dict) -> tuple[datetime, datetime]:
    """Inclusive Paris days -> [from 00:00, to+1 00:00[ in UTC."""
    try:
        first, last = (date.fromisoformat(args[k]) for k in ("from_date", "to_date"))
    except (KeyError, TypeError, ValueError):
        raise DomainError(400, "INVALID_ARGS")
    if last < first or (last - first).days + 1 > MAX_DAYS:
        raise DomainError(400, "INVALID_PERIOD")

    def paris(d: date) -> datetime:
        return datetime.combine(d, time(), PARIS).astimezone(timezone.utc)

    return paris(first), paris(last + timedelta(days=1))


def _list_spaces(db: Session, organization: str, args: dict, now: datetime) -> dict:
    spaces = db.scalars(select(Space).where(Space.organization == organization, Space.is_active.is_(True))
                        .order_by(Space.name)).all()
    return {"spaces": [{"id": str(s.id), "name": s.name, "type": s.type.value, "capacity": s.capacity,
                        "floor": s.floor, "equipment": s.equipment} for s in spaces]}


def _company_insights(db: Session, organization: str, args: dict, now: datetime) -> dict:
    frm, to = _period(args)
    body = company.compute(db, organization, frm, to, now, max_days=MAX_DAYS)
    # Table rows and a capped recommendation list keep 20 spaces under 8 kB.
    return {"period": body["period"], "previous_period": body["previous_period"], "status": body["status"],
            "totals": _round(body["totals"]), "previous_totals": _round(body["previous_totals"]),
            "spaces": {"columns": COLUMNS, "rows": [_row(s) for s in body["spaces"]]},
            "summary": body["summary"],
            "recommendations": [{k: v for k, v in r.items() if k != "space_id"}
                                for r in body["recommendations"][:MAX_RECOMMENDATIONS]]}


def _space_insights(db: Session, organization: str, args: dict, now: datetime) -> dict:
    try:
        space_id = UUID(str(args["space_id"]))
    except (KeyError, ValueError):
        raise DomainError(400, "INVALID_ARGS")
    frm, to = _period(args)
    space = booking.space_in(db, space_id, organization)
    body = insights.compute(db, space.id, frm, to, now)
    kpis = body["kpis"]  # used_pct as company_insights and the dashboard compute it
    profile: dict[int, Counter] = {}
    for h in body["hourly"]:
        hour = datetime.fromisoformat(h["start_at"]).astimezone(PARIS).hour
        profile.setdefault(hour, Counter()).update({k: h[k] for k in ("reserved_min", "used_min", "occupied_min")})
    return {"space": {"id": str(space.id), "name": space.name}, "period": body["period"], "status": body["status"],
            "kpis": _round({**kpis, "used_pct": _rate(kpis["occupied_reserved_min"], kpis["reserved_initial_min"])}),
            "by_hour": [{"hour": h, **profile[h]} for h in sorted(profile) if any(profile[h].values())]}


_RUN = {"list_spaces": _list_spaces, "company_insights": _company_insights, "space_insights": _space_insights}


def run(db: Session, organization: str, name: str, args: dict, now: datetime) -> dict:
    """Result for the model; a refusal is `{"error": code}`, never an exception."""
    fn = _RUN.get(name)
    if fn is None:
        return {"error": "UNKNOWN_TOOL"}
    try:
        return fn(db, organization, args if isinstance(args, dict) else {}, now)
    except DomainError as e:
        return {"error": e.code}
