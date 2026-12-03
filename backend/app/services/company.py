"""Company-wide insights for the FM dashboard: one row per active space, totals, the previous period,
French summary sentences and deterministic recommendations (no AI)."""
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import DomainError
from app.models import Space
from app.services import insights, settings
from app.services.insights import MINUTE, _pct, _rate, _s
from app.services.notifications import PARIS, iso

COUNTERS = ("period_min", "observed_min", "unknown_min", "occupied_reserved_min", "occupied_unreserved_min",
            "reserved_empty_min", "released_min", "reserved_initial_min", "no_show_count", "evaluated_count")
# Thresholds from the pilot report rules.
RULES = {"coverage_pct": 80, "observed_min": 300, "unreserved_pct": 10, "unreserved_min": 30,
         "reserved_empty_pct": 20, "reserved_min": 120, "underuse_pct": 20, "underuse_days": 10}
MAX_SPACES = 50
PLURAL = {"meeting_room": "salles de réunion", "individual_booth": "bulles"}
LEVELS = ("bad", "warn", "good")
WEEKDAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")


def _kpis(values: dict) -> dict:
    k = {key: values[key] for key in COUNTERS}
    return {**k, "coverage_pct": _rate(k["observed_min"], k["period_min"]),
            "used_pct": _rate(k["occupied_reserved_min"], k["reserved_initial_min"])}


def _total(kpis: list[dict]) -> dict:
    return _kpis({key: sum(k[key] for k in kpis) for key in COUNTERS})


def _occupied(k: dict) -> int:
    return k["occupied_reserved_min"] + k["occupied_unreserved_min"]


def reliable(k: dict) -> bool:
    return (k["coverage_pct"] or 0) >= RULES["coverage_pct"] and k["observed_min"] >= RULES["observed_min"]


def duration(minutes: int) -> str:
    """"41 h 20", "24 h", "37 min", like the frontend's fmtDuration."""
    h, m = divmod(minutes, 60)
    return f"{m} min" if not h else f"{h} h {m:02d}" if m else f"{h} h"


def compute(db: Session, organization: str, frm: datetime, to: datetime, now: datetime, *, max_days: int = 31) -> dict:
    if any(t.second or t.microsecond for t in (frm, to)) or frm >= to:
        raise DomainError(400, "INVALID_PERIOD")
    days = ((to - MINUTE).astimezone(PARIS).date() - frm.astimezone(PARIS).date()).days + 1  # Paris days touched
    if days > max_days:
        raise DomainError(400, "INVALID_PERIOD")
    spaces = db.scalars(select(Space).where(
        Space.organization == organization, Space.is_active.is_(True)).order_by(Space.name)).all()
    if len(spaces) > MAX_SPACES:
        raise DomainError(400, "TOO_MANY_SPACES")

    def back(t: datetime) -> datetime:
        """Same Paris wall-clock time `days` calendar days earlier (DST-safe)."""
        return (t.astimezone(PARIS) - timedelta(days=days)).astimezone(timezone.utc)

    def is_open(a: datetime, b: datetime) -> bool:
        return any(max(o, a) < min(c, b) for o, c in insights.opening(hours, a, b))

    hours = settings.get(db, organization)
    for _ in range(7):  # a short window on closed days goes back to the last open one (Monday -> Friday)
        if is_open(back(frm), back(to)):
            break
        days += 1

    rows, by_hour = [], Counter()  # (Paris weekday, hour) -> occupied minutes over the spaces
    for space in spaces:
        current = insights.compute(db, space.id, frm, to, now)
        for h in current["hourly"]:
            t = datetime.fromisoformat(h["start_at"]).astimezone(PARIS)
            by_hour[(t.weekday(), t.hour)] += h["occupied_min"]
        kpis = _kpis(current["kpis"])
        # The shifted "now" cuts the previous period where the current one is cut.
        previous = _kpis(insights.compute(db, space.id, back(frm), back(to), back(now))["kpis"])
        rows.append({"id": str(space.id), "name": space.name, "type": space.type.value, "capacity": space.capacity,
                     "floor": space.floor, "equipment": space.equipment, "kpis": kpis, "previous": previous,
                     "reliable": reliable(kpis)})
    totals, previous_totals = _total([r["kpis"] for r in rows]), _total([r["previous"] for r in rows])
    end = min(to, now)
    open_days = sum(max(a, frm) < min(b, end) for a, b in insights.opening(hours, frm, end))
    observed = totals["observed_min"]
    if not is_open(frm, to):
        status = "closed"
    else:
        status = "no_data" if not observed else "ok" if observed == totals["period_min"] else "partial"
    return {
        "period": {"from": iso(frm), "to": iso(to)}, "previous_period": {"from": iso(back(frm)), "to": iso(back(to))},
        "status": status, "totals": totals, "previous_totals": previous_totals, "spaces": rows,
        "summary": _summary(rows, totals, previous_totals, status, by_hour),
        "recommendations": _recommendations(rows, open_days) if status != "closed" else [],
    }


def _summary(rows: list[dict], t: dict, before: dict, status: str, by_hour: Counter) -> list[dict]:
    """Sentences with a tone: "good" for a favourable gap, "bad" for a problem, None otherwise."""
    out = []

    def say(text, tone=None):
        out.append({"text": text, "tone": tone})

    if not rows:
        say("Aucun espace suivi.")
        return out
    if status in ("closed", "no_data"):
        say("Aucune heure ouvrée sur la période." if status == "closed" else "Aucune mesure sur la période.")
        return out
    say(f"{duration(t['reserved_initial_min'])} réservées sur les heures ouvrées.")
    if t["used_pct"] is not None:
        say(f"{duration(t['occupied_reserved_min'])} occupées avec réservation, "
            f"soit {_pct(t['occupied_reserved_min'], t['reserved_initial_min'])} % du temps réservé.")
        if before["used_pct"] is not None:
            diff = t["used_pct"] - before["used_pct"]
            d = int(Decimal(abs(diff)).quantize(Decimal(1), ROUND_HALF_UP))
            if d:
                say(f"{d} point{_s(d)} de {'plus' if diff > 0 else 'moins'} que la période précédente.",
                    "good" if diff > 0 else "bad")
            else:
                say("Part stable par rapport à la période précédente.")
    for key, label in (("reserved_empty_min", "réservées sans personne"), ("occupied_unreserved_min", "occupées sans réservation")):
        if t[key]:
            top = max(rows, key=lambda r: r["kpis"][key])
            say(f"{duration(t[key])} {label}, dont {duration(top['kpis'][key])} pour {top['name']}.", "bad")
    if t["released_min"]:
        say(f"{duration(t['released_min'])} libérées après une absence.", "good")
    # Busiest two consecutive hours of one weekday, one hour when its neighbour is empty.
    busy = [k for k in sorted(by_hour) if by_hour[k]]
    if busy:
        day, hour = max(busy, key=lambda k: by_hour[k] + by_hour[(k[0], k[1] + 1)])
        end = hour + 2 if by_hour[(day, hour + 1)] else hour + 1
        say(f"Pic d'usage : {WEEKDAYS[day]} entre {hour} h et {end} h.")
    return out


def _recommendations(rows: list[dict], open_days: int) -> list[dict]:
    """Sorted bad, warn, good, then by the minutes at stake. Comparisons stay within one space type."""
    found = []

    def add(row, kind, level, volume, text):
        found.append((LEVELS.index(level), -volume, {"space_id": row["id"], "kind": kind, "level": level, "text": text}))

    blind = [r for r in rows if r["kpis"]["period_min"] and not r["reliable"]]
    if len(blind) >= 3:  # one company line instead of a wall of identical warnings
        add({"id": None}, "COVERAGE", "warn", sum(r["kpis"]["unknown_min"] for r in blind),
            f"{len(blind)} espaces : mesures insuffisantes pour conclure sur cette période.")
    for r in rows:
        k, name = r["kpis"], r["name"]
        if not k["period_min"]:
            continue
        if not r["reliable"]:
            if len(blind) < 3:
                add(r, "COVERAGE", "warn", k["unknown_min"],
                    f"{name} : mesures sur {_pct(k['observed_min'], k['period_min'])} % des heures ouvrées, vérifier le capteur."
                    if k["coverage_pct"] < RULES["coverage_pct"]
                    else f"{name} : {duration(k['observed_min'])} mesurées seulement, période trop courte pour conclure.")
            continue
        occupied, alone = _occupied(k), k["occupied_unreserved_min"]
        if alone >= RULES["unreserved_min"] and 100 * alone >= RULES["unreserved_pct"] * occupied:
            add(r, "UNRESERVED", "warn", alone,
                f"{name} : {duration(alone)} occupées sans réservation, {_pct(alone, occupied)} % du temps occupé.")
        empty, booked = k["reserved_empty_min"], k["reserved_initial_min"]
        if booked >= RULES["reserved_min"] and 100 * empty >= RULES["reserved_empty_pct"] * booked:
            add(r, "RESERVED_EMPTY", "bad", empty,
                f"{name} : {duration(empty)} réservées sans personne sur {duration(booked)} ({_pct(empty, booked)} %).")
        if open_days >= RULES["underuse_days"] and 100 * occupied < RULES["underuse_pct"] * k["observed_min"]:
            text = f"{name} : occupée {_pct(occupied, k['observed_min'])} % du temps mesuré sur {open_days} jours ouvrés"
            peers = [p["kpis"] for p in rows if p is not r and p["reliable"] and p["type"] == r["type"]]
            if peers:
                text += f", contre {_pct(sum(map(_occupied, peers)), sum(p['observed_min'] for p in peers))} % " \
                        f"pour les autres {PLURAL[r['type']]}"
            add(r, "UNDERUSE", "bad", k["observed_min"] - occupied, text + ".")
    for kind_of_space, label in PLURAL.items():
        ranked = [r for r in rows if r["reliable"] and r["type"] == kind_of_space and r["kpis"]["used_pct"] is not None]
        if len(ranked) >= 2:  # a best needs someone to beat
            best = max(ranked, key=lambda r: r["kpis"]["used_pct"])
            k = best["kpis"]
            add(best, "BEST", "good", k["occupied_reserved_min"],
                f"{best['name']} : {_pct(k['occupied_reserved_min'], k['reserved_initial_min'])} % du temps réservé "
                f"est occupé, le meilleur taux des {label}.")
    return [rec for *_, rec in sorted(found, key=lambda f: f[:2])]
