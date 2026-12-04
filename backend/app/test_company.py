"""Company-wide insights: one row per space, totals, previous period, summary and rules."""
from datetime import datetime, timedelta

import pytest

from app.models import Observation
from app.models.enums import ObservationKind, Presence, ReservationStatus, Source, SpaceType
from app.services import company
from app.testkit import MIN, PARIS, at, book, iso, make_space

FM = ["facility-managers"]
ROOM, BOOTH = SpaceType.MEETING_ROOM, SpaceType.INDIVIDUAL_BOOTH


def measure(db, space, presence, start, end):
    """One observation at the start of every minute of [start, end[."""
    db.add_all(Observation(
        device_id=f"esp32-{space.name}", space_id=space.id, boot_id="b", seq=int((start + i * MIN).timestamp()),
        kind=ObservationKind.HEARTBEAT, presence=presence, target=None, observed_at=start + i * MIN,
        received_at=start + i * MIN, clock_synced=True, source=Source.SIMULATED,
    ) for i in range((end - start) // MIN))
    db.commit()


def get(client, frm, to):
    return client.get("/api/v1/insights/company", params={"from": iso(frm), "to": iso(to)})


@pytest.fixture
def fm(claims, frozen_clock):
    claims["groups"] = FM
    frozen_clock.now = at("18:01")


@pytest.fixture
def rooms(db):
    """Monday 2 Nov: A used as booked, B booked 3 h and used 1 h, C measured 1 h only."""
    a, b, c = (make_space(db, f"Salle {n}", ROOM, 6, device=False) for n in "ABC")
    book(db, a, at("09:00"), at("13:00"))
    measure(db, a, Presence.PRESENT, at("09:00"), at("13:00"))
    measure(db, a, Presence.ABSENT, at("13:00"), at("18:00"))
    book(db, b, at("09:00"), at("12:00"))
    measure(db, b, Presence.PRESENT, at("09:00"), at("10:00"))
    measure(db, b, Presence.ABSENT, at("10:00"), at("18:00"))
    measure(db, c, Presence.ABSENT, at("09:00"), at("10:00"))
    return a, b, c


def test_company_duration():
    assert [company.duration(m) for m in (37, 60, 2480)] == ["37 min", "1 h", "41 h 20"]


def test_company_isolation(client, db, fm):
    mine = make_space(db, "Salle A", ROOM, 6, device=False)
    make_space(db, "Salle B", ROOM, 6, device=False, organization="demo-b")
    make_space(db, "Salle C", ROOM, 6, device=False, is_active=False)

    body = get(client, at("09:00"), at("18:00")).json()

    assert [s["id"] for s in body["spaces"]] == [str(mine.id)]


def test_company_types(client, db, fm):
    make_space(db, "Bulle 1", BOOTH, 1, device=False, floor=2, equipment=["écran"])
    make_space(db, "Salle A", ROOM, 6, device=False)

    spaces = get(client, at("09:00"), at("18:00")).json()["spaces"]

    assert [(s["name"], s["type"], s["capacity"], s["floor"], s["equipment"]) for s in spaces] == [
        ("Bulle 1", "individual_booth", 1, 2, ["écran"]), ("Salle A", "meeting_room", 6, 0, [])]


def test_company_totals(client, fm, rooms):
    body = get(client, at("09:00"), at("18:00")).json()

    for key in company.COUNTERS:
        assert body["totals"][key] == sum(s["kpis"][key] for s in body["spaces"])
    assert (body["totals"]["period_min"], body["totals"]["observed_min"], body["status"]) == (1620, 1140, "partial")
    assert body["totals"]["used_pct"] == pytest.approx(100 * 300 / 420)
    assert body["summary"] == [
        {"text": "7 h réservées sur les heures ouvrées.", "tone": None},
        {"text": "5 h occupées avec réservation, soit 71,4 % du temps réservé.", "tone": None},
        {"text": "2 h réservées sans personne, dont 2 h pour Salle B.", "tone": "bad"},
        {"text": "Pic d'usage : lundi entre 9 h et 11 h.", "tone": None},  # 9 h 120 min, 10 h 60 min over both rooms
    ]


def test_company_previous_period(db, fm):
    make_space(db, "Salle A", ROOM, 6, device=False)
    # The previous week starts before the switch to winter time (25 Oct).
    frm, to = datetime(2026, 10, 26, tzinfo=PARIS), datetime(2026, 11, 2, tzinfo=PARIS)

    result = company.compute(db, "demo-a", frm, to, at("12:00"))

    assert result["previous_period"] == {"from": iso(datetime(2026, 10, 19, tzinfo=PARIS)), "to": iso(frm)}
    assert result["previous_totals"]["period_min"] == result["totals"]["period_min"] == 5 * 540
    assert result["spaces"][0]["previous"]["period_min"] == 5 * 540


@pytest.mark.parametrize("used_until, gap", [
    ("10:41", {"text": "1 point de plus que la période précédente.", "tone": "good"}),  # +0.5 point, half up
    ("10:45", {"text": "3 points de plus que la période précédente.", "tone": "good"}),  # +2.5 points, half up
    ("10:39", {"text": "1 point de moins que la période précédente.", "tone": "bad"}),
])
def test_company_summary_gap(db, used_until, gap):
    space = make_space(db, "Salle A", ROOM, 6, device=False)
    for day, until in ((2, "10:40"), (3, used_until)):  # 200 min booked; Monday 100 used
        book(db, space, at("09:00", day), at("12:20", day))
        measure(db, space, Presence.PRESENT, at("09:00", day), at(until, day))

    summary = company.compute(db, "demo-a", at("09:00", 3), at("18:00", 3), at("18:01", 3))["summary"]

    assert summary[2] == gap


def test_company_summary_peak_and_release(db):
    space = make_space(db, "Salle A", ROOM, 6, device=False)
    book(db, space, at("14:00", 3), at("16:00", 3), status=ReservationStatus.RELEASED, released_at=at("14:10", 3))
    measure(db, space, Presence.ABSENT, at("09:00", 3), at("14:00", 3))
    measure(db, space, Presence.ABSENT, at("14:00", 3), at("17:00", 3))
    measure(db, space, Presence.PRESENT, at("17:00", 3), at("17:30", 3))  # a lone half hour: a one-hour peak

    summary = company.compute(db, "demo-a", at("09:00", 3), at("18:00", 3), at("18:01", 3))["summary"]

    assert summary[-2:] == [{"text": "1 h 50 libérées après une absence.", "tone": "good"},
                            {"text": "Pic d'usage : mardi entre 17 h et 18 h.", "tone": None}]


def test_company_previous_open_day(db):
    make_space(db, "Salle A", ROOM, 6, device=False)

    result = company.compute(db, "demo-a", at("00:00", 2), at("00:00", 3), at("12:00", 2))  # Monday

    assert result["previous_period"] == {"from": iso(datetime(2026, 10, 30, tzinfo=PARIS)),
                                         "to": iso(datetime(2026, 10, 31, tzinfo=PARIS))}  # Friday
    assert result["previous_totals"]["period_min"] == 180  # Friday cut at 12:00 like Monday


def test_company_morning_before_opening(db):
    """The dashboard sends whole Paris days: before opening, an open day has no data yet, it is not closed."""
    make_space(db, "Salle A", ROOM, 6, device=False)

    result = company.compute(db, "demo-a", at("00:00", 2), at("00:00", 3), at("08:00", 2))

    assert (result["status"], result["totals"]["period_min"]) == ("no_data", 0)


def test_company_coverage_grouped(db):
    for n in "AB":
        make_space(db, f"Salle {n}", ROOM, 6, device=False)

    def coverage():
        recs = company.compute(db, "demo-a", at("09:00"), at("18:00"), at("18:01"))["recommendations"]
        return [(r["space_id"] is None, r["kind"], r["level"], r["text"]) for r in recs]

    assert [c[:3] for c in coverage()] == [(False, "COVERAGE", "warn")] * 2
    make_space(db, "Salle C", ROOM, 6, device=False)
    assert coverage() == [(True, "COVERAGE", "warn", "3 espaces : mesures insuffisantes pour conclure sur cette période.")]


def test_company_empty(client, db, fm):
    make_space(db, "Salle B", ROOM, 6, device=False, organization="demo-b")

    response = get(client, at("09:00"), at("18:00"))

    assert response.status_code == 200
    body = response.json()
    assert (body["spaces"], body["status"], body["summary"], body["recommendations"]) == (
        [], "no_data", [{"text": "Aucun espace suivi.", "tone": None}], [])


def test_company_closed_day(client, db, fm, frozen_clock):
    space = make_space(db, "Salle A", ROOM, 6, device=False)
    measure(db, space, Presence.PRESENT, at("10:00", 7), at("11:00", 7))
    frozen_clock.now = at("18:01", 7)

    body = get(client, at("00:00", 7), at("00:00", 8)).json()  # Saturday

    assert (body["status"], body["summary"], body["recommendations"]) == (
        "closed", [{"text": "Aucune heure ouvrée sur la période.", "tone": None}], [])


def test_company_period_limit(client, db, fm):
    start = datetime(2026, 10, 1, tzinfo=PARIS)

    assert get(client, start, start + timedelta(days=31)).status_code == 200
    response = get(client, start, start + timedelta(days=32))

    assert (response.status_code, response.json()) == (400, {"detail": "INVALID_PERIOD"})


def test_company_too_many_spaces(client, db, fm):
    for n in range(51):
        make_space(db, f"Bulle {n}", BOOTH, 1, device=False)

    response = get(client, at("09:00"), at("18:00"))

    assert (response.status_code, response.json()) == (400, {"detail": "TOO_MANY_SPACES"})


def test_company_rules(client, fm, rooms):
    a, b, c = rooms

    body = get(client, at("09:00"), at("18:00")).json()

    assert body["recommendations"] == [
        {"space_id": str(b.id), "kind": "RESERVED_EMPTY", "level": "bad",
         "text": "Salle B : 2 h réservées sans personne sur 3 h (66,7 %)."},
        {"space_id": str(c.id), "kind": "COVERAGE", "level": "warn",
         "text": "Salle C : mesures sur 11,1 % des heures ouvrées, vérifier le capteur."},
        {"space_id": str(a.id), "kind": "BEST", "level": "good",
         "text": "Salle A : 100 % du temps réservé est occupé, le meilleur taux des salles de réunion."},
    ]
    assert [s["reliable"] for s in body["spaces"]] == [True, True, False]


def test_company_underuse_and_unreserved(db):
    """Two booths over 10 open days; the meeting room is another type and stays out of the comparison."""
    low, busy = make_space(db, "Bulle 1", BOOTH, 1, device=False), make_space(db, "Bulle 2", BOOTH, 1, device=False)
    room = make_space(db, "Salle A", ROOM, 6, device=False)
    for day in (2, 3, 4, 5, 6, 9, 10, 11, 12, 13):
        book(db, low, at("09:00", day), at("10:00", day))
        measure(db, low, Presence.PRESENT, at("09:00", day), at("10:00", day))
        measure(db, low, Presence.ABSENT, at("10:00", day), at("18:00", day))
        measure(db, busy, Presence.PRESENT, at("09:00", day), at("18:00", day))
        measure(db, room, Presence.ABSENT, at("09:00", day), at("18:00", day))

    result = company.compute(db, "demo-a", at("00:00", 2), at("00:00", 14), at("08:00", 16))

    assert [(r["space_id"], r["kind"], r["level"], r["text"]) for r in result["recommendations"]] == [
        (str(room.id), "UNDERUSE", "bad", "Salle A : occupée 0 % du temps mesuré sur 10 jours ouvrés."),
        (str(low.id), "UNDERUSE", "bad",
         "Bulle 1 : occupée 11,1 % du temps mesuré sur 10 jours ouvrés, contre 100 % pour les autres bulles."),
        (str(busy.id), "UNRESERVED", "warn", "Bulle 2 : 90 h occupées sans réservation, 100 % du temps occupé."),
    ]


def test_company_requires_fm(client):
    assert get(client, at("09:00"), at("18:00")).status_code == 403
