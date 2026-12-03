"""Exigences POC §6.2, data set J-01 and its variants (Salle A, 09:00-12:00 Paris)."""
from datetime import datetime
from unittest.mock import ANY

import pytest

from app.models import AbsenceEpisode, Observation, OrgSettings
from app.models.enums import EpisodeKind, EpisodeOutcome, ObservationKind, Presence, ReservationStatus, Source, SpaceType
from app.services import insights, settings
from app.testkit import MIN, PARIS, at, book, iso, make_space

FM = ["facility-managers"]


def minutes(db, space, presence, start, end, day=2):
    """One valid observation at the start of every minute of [start, end[."""
    when = at(start, day)
    while when < at(end, day):
        db.add(Observation(
            device_id="esp32-A", space_id=space.id, boot_id="b", seq=int(when.timestamp()),
            kind=ObservationKind.HEARTBEAT, presence=presence, target=None, observed_at=when, received_at=when,
            clock_synced=True, source=Source.SIMULATED,
        ))
        when += MIN
    db.commit()


@pytest.fixture
def salle(db):
    return make_space(db, "Salle A", SpaceType.MEETING_ROOM, 6, device=False)


def j01(db, salle, released=True):
    book(db, salle, at("09:00"), at("10:00"))  # R-A
    rb = book(db, salle, at("11:00"), at("12:00"),
              **({"status": ReservationStatus.RELEASED, "released_at": at("11:10")} if released else {}))
    if released:
        db.add(AbsenceEpisode(reservation_id=rb.id, kind=EpisodeKind.NO_SHOW, opened_at=at("11:00"),
                              deadline_at=at("11:10"), outcome=EpisodeOutcome.RELEASED, closed_at=at("11:10")))
        db.commit()
    minutes(db, salle, Presence.PRESENT, "09:00", "10:30")


def test_j01(client, db, claims, frozen_clock, salle):
    j01(db, salle)
    minutes(db, salle, Presence.ABSENT, "10:30", "12:00")
    frozen_clock.now = at("12:01")
    claims["groups"] = FM

    response = client.get(f"/api/v1/spaces/{salle.id}/insights", params={"from": iso(at("09:00")), "to": iso(at("12:00"))})

    assert response.status_code == 200
    body = response.json()
    assert body["kpis"] == {
        "period_min": 180, "observed_min": 180, "unknown_min": 0, "occupied_min": 90,
        "occupied_reserved_min": 60, "occupied_unreserved_min": 30, "occupancy_pct": 50.0,
        "reserved_initial_min": 120, "reserved_initial_pct": pytest.approx(200 / 3),  # rates are not rounded
        "no_show_count": 1, "evaluated_count": 2, "not_evaluated_count": 0, "no_show_pct": 50.0,
        "released_min": 50, "releases_succeeded": 1, "releases_failed": 0, "coverage_pct": 100.0,
        "reserved_empty_min": 10,  # R-B no-show, 11:00-11:10
    }
    assert body["summary"]["text"] == (
        "Pour Salle A, de 09:00 à 12:00, l'occupation observée est de 90 minutes sur 180 (50 %), "
        "dont 60 minutes pendant une réservation et 30 minutes sans réservation. "
        "1 no-show sur 2 réservations évaluées. 50 minutes libérées (1 libération réussie, 0 échouée). "
        "Les observations couvrent toute la période."
    )
    assert (body["summary"]["mode"], body["summary"]["model_version"]) == ("template_fallback", None)
    assert body["no_shows"] == [{
        "reservation_id": ANY, "start_at": iso(at("11:00")), "end_at": iso(at("12:00")), "released_at": iso(at("11:10")),
    }]
    assert {k: body[k] for k in ("schema_version", "room_id", "period", "generated_at", "as_of", "rules_version",
                                 "source_mode", "status", "warnings", "recommendations")} == {
        "schema_version": "1.0", "room_id": str(salle.id), "period": {"from": iso(at("09:00")), "to": iso(at("12:00"))},
        "generated_at": iso(at("12:01")), "as_of": iso(at("12:01")), "rules_version": "1.0",
        "source_mode": "simulated", "status": "ok", "warnings": [], "recommendations": [],
    }
    assert body["summary"]["facts_revision"] == body["data_revision"]


def test_j02_partial_coverage(db, salle):
    j01(db, salle, released=False)
    minutes(db, salle, Presence.ABSENT, "10:30", "11:00")
    minutes(db, salle, Presence.ABSENT, "11:20", "12:00")  # unknown 11:00-11:20

    result = insights.compute(db, salle.id, at("09:00"), at("12:00"), at("12:01"))

    k = result["kpis"]
    assert (k["observed_min"], k["occupied_min"], k["occupancy_pct"], k["coverage_pct"], k["unknown_min"]) == (
        160, 90, 56.25, pytest.approx(800 / 9), 20)
    assert (k["no_show_count"], k["evaluated_count"], k["not_evaluated_count"], k["no_show_pct"], k["released_min"]) == (
        0, 1, 1, 0.0, 0)
    assert (result["status"], result["warnings"], result["no_shows"]) == ("partial", ["MISSING_SENSOR_DATA"], [])
    assert result["summary"]["text"].endswith(
        "0 no-show sur 1 réservation évaluée. Les observations couvrent 88,9 % de la période (20 minutes inconnues).")


def test_j04_no_data(db, salle):
    result = insights.compute(db, salle.id, at("09:00"), at("10:00"), at("12:00"))

    k = result["kpis"]
    assert (k["observed_min"], k["occupancy_pct"], k["coverage_pct"], k["no_show_pct"], k["reserved_initial_min"]) == (
        0, None, 0.0, None, 0)
    assert (result["status"], result["source_mode"]) == ("no_data", None)
    assert result["summary"]["text"] == (
        "Pour Salle A, de 09:00 à 10:00, l'occupation ne peut pas être évaluée faute d'observations. "
        "Aucune réservation n'a pu être évaluée pour les no-shows. "
        "Les observations couvrent 0 % de la période (60 minutes inconnues)."
    )


def test_j05_replay_is_stable(db, salle):
    j01(db, salle)
    minutes(db, salle, Presence.ABSENT, "10:30", "12:00")

    first = insights.compute(db, salle.id, at("09:00"), at("12:00"), at("12:01"))

    assert insights.compute(db, salle.id, at("09:00"), at("12:00"), at("12:01")) == first


def test_period_after_now_is_cut(db, salle):
    result = insights.compute(db, salle.id, at("09:00"), at("12:00"), at("10:30:20"))

    assert result["period"] == {"from": iso(at("09:00")), "to": iso(at("10:30"))}


def test_no_elapsed_minute_is_no_data(client, db, claims, frozen_clock, salle):
    # "Today" just after midnight: valid as sent, nothing elapsed yet.
    frozen_clock.now = at("00:00:30", day=3)
    claims["groups"] = FM

    response = client.get(f"/api/v1/spaces/{salle.id}/insights",
                          params={"from": iso(at("00:00", day=3)), "to": iso(at("00:00", day=4))})

    assert response.status_code == 200
    body = response.json()
    assert body["kpis"] == {
        "period_min": 0, "observed_min": 0, "unknown_min": 0, "occupied_min": 0, "occupied_reserved_min": 0,
        "occupied_unreserved_min": 0, "occupancy_pct": None, "reserved_initial_min": 0, "reserved_initial_pct": None,
        "no_show_count": 0, "evaluated_count": 0, "not_evaluated_count": 0, "no_show_pct": None,
        "released_min": 0, "releases_succeeded": 0, "releases_failed": 0, "coverage_pct": None,
        "reserved_empty_min": 0,
    }
    assert (body["status"], body["no_shows"], body["warnings"]) == ("no_data", [], [])
    assert body["period"] == {"from": iso(at("00:00", day=3)), "to": iso(at("00:00", day=3))}
    assert body["summary"]["text"] == (
        "Pour Salle A, de 00:00 à 00:00, l'occupation ne peut pas être évaluée faute d'observations. "
        "Aucune réservation n'a pu être évaluée pour les no-shows."
    )


def test_insights_access_and_errors(client, db, claims, salle):
    url = f"/api/v1/spaces/{salle.id}/insights"
    period = {"from": iso(at("09:00")), "to": iso(at("10:00"))}
    assert client.get(url, params=period).status_code == 403
    claims["groups"] = FM

    for bad in ({"from": iso(at("09:00:30")), "to": period["to"]}, {"from": period["to"], "to": period["from"]}):
        response = client.get(url, params=bad)
        assert (response.status_code, response.json()) == (400, {"detail": "INVALID_PERIOD"})
    missing = client.get("/api/v1/spaces/00000000-0000-0000-0000-000000000000/insights", params=period)
    assert (missing.status_code, missing.json()) == (404, {"detail": "SPACE_NOT_FOUND"})


def test_hourly_series(client, db, claims, frozen_clock, salle):
    j01(db, salle)
    minutes(db, salle, Presence.ABSENT, "10:30", "12:00")
    frozen_clock.now = at("12:01")
    claims["groups"] = FM

    # 09:30 to 12:00: a first bucket cut at the period start, then two whole hours.
    body = client.get(f"/api/v1/spaces/{salle.id}/insights", params={"from": iso(at("09:30")), "to": iso(at("12:00"))}).json()

    assert body["hourly"] == [
        {"start_at": iso(at("09:00")), "reserved_min": 30, "used_min": 30, "occupied_min": 30},
        {"start_at": iso(at("10:00")), "reserved_min": 0, "used_min": 0, "occupied_min": 30},  # present until 10:30, not reserved
        {"start_at": iso(at("11:00")), "reserved_min": 60, "used_min": 0, "occupied_min": 0},  # no-show, released at 11:10
    ]
    assert sum(h["reserved_min"] for h in body["hourly"]) == body["kpis"]["reserved_initial_min"]
    assert sum(h["used_min"] for h in body["hourly"]) == body["kpis"]["occupied_reserved_min"]


def test_hourly_series_is_empty_without_elapsed_minute(db, salle):
    assert insights.compute(db, salle.id, at("09:00"), at("10:00"), at("08:00"))["hourly"] == []


def test_night_minutes_ignored(db, salle):
    minutes(db, salle, Presence.PRESENT, "20:00", "21:00", day=3)  # Tuesday evening, after 18:00

    k = insights.compute(db, salle.id, at("00:00", day=3), at("00:00", day=4), at("00:00", day=4))["kpis"]

    assert (k["period_min"], k["occupied_min"], k["occupied_unreserved_min"]) == (540, 0, 0)


def test_reserved_empty(db, salle):
    book(db, salle, at("10:00"), at("11:00"), status=ReservationStatus.RELEASED, released_at=at("10:10"))
    minutes(db, salle, Presence.ABSENT, "10:00", "10:10")

    k = insights.compute(db, salle.id, at("10:00"), at("11:00"), at("12:00"))["kpis"]

    assert (k["reserved_empty_min"], k["released_min"]) == (10, 0)  # released minutes unmeasured: unknown


def test_durations_are_disjoint(db, salle):
    book(db, salle, at("10:00"), at("12:00"), status=ReservationStatus.RELEASED, released_at=at("10:10"))
    book(db, salle, at("10:30"), at("12:00"))  # the rest rebooked by someone else
    minutes(db, salle, Presence.ABSENT, "10:00", "10:30")
    minutes(db, salle, Presence.PRESENT, "10:30", "12:00")

    k = insights.compute(db, salle.id, at("10:00"), at("12:00"), at("12:01"))["kpis"]

    assert (k["occupied_reserved_min"], k["occupied_unreserved_min"], k["reserved_empty_min"], k["released_min"]) == (
        90, 0, 10, 20)  # released: 10:10-10:30 only, measured empty and not rebooked
    parts = ("occupied_reserved_min", "occupied_unreserved_min", "reserved_empty_min", "released_min", "unknown_min")
    assert sum(k[p] for p in parts) <= k["period_min"]


def test_weekend_closed(db, salle):
    book(db, salle, at("10:00", day=7), at("11:00", day=7))

    result = insights.compute(db, salle.id, at("00:00", day=7), at("00:00", day=8), at("00:00", day=9))

    k = result["kpis"]
    assert (k["period_min"], k["reserved_initial_min"], result["status"]) == (0, 0, "closed")
    assert len(result["hourly"]) == 24 and not any(h["reserved_min"] for h in result["hourly"])  # same shape, closed hours 0
    assert (k["occupancy_pct"], k["coverage_pct"], k["reserved_initial_pct"], k["no_show_pct"]) == (None,) * 4


def test_custom_hours(db, salle):
    db.add(OrgSettings(organization="demo-a", **{**settings.DEFAULTS, "open_hour": 8, "close_hour": 20, "open_days": "123456"}))
    db.commit()

    result = insights.compute(db, salle.id, at("00:00", day=7), at("00:00", day=8), at("00:00", day=9))

    assert result["kpis"]["period_min"] == 720


def test_dst_day(db, salle):
    db.add(OrgSettings(organization="demo-a", **{**settings.DEFAULTS, "open_days": "1234567"}))
    db.commit()
    sunday = datetime(2026, 3, 29, tzinfo=PARIS)  # 23 hours long: clocks jump from 02:00 to 03:00

    db.add(Observation(  # 09:30 Paris: open, but outside a mask shifted by the DST hour
        device_id="esp32-A", space_id=salle.id, boot_id="b", seq=1, kind=ObservationKind.HEARTBEAT,
        presence=Presence.PRESENT, target=None, observed_at=datetime(2026, 3, 29, 9, 30, tzinfo=PARIS),
        received_at=datetime(2026, 3, 29, 9, 30, tzinfo=PARIS), clock_synced=True, source=Source.SIMULATED,
    ))
    db.commit()

    result = insights.compute(db, salle.id, sunday, datetime(2026, 3, 30, tzinfo=PARIS), at("00:00"))

    assert (result["kpis"]["period_min"], result["kpis"]["occupied_min"]) == (540, 1)


def test_presence_after_hours_still_evaluates_no_show(db, salle):
    book(db, salle, at("18:00", day=3), at("19:00", day=3))
    minutes(db, salle, Presence.PRESENT, "18:00", "18:05", day=3)

    k = insights.compute(db, salle.id, at("00:00", day=3), at("00:00", day=4), at("00:00", day=4))["kpis"]

    assert (k["evaluated_count"], k["not_evaluated_count"], k["occupied_min"]) == (1, 0, 0)


def test_closed_only_without_open_minutes(db, salle):
    # 08:00 Paris: Tuesday has opening hours still to come, Saturday has none.
    tuesday = insights.compute(db, salle.id, at("00:00", day=3), at("00:00", day=4), at("08:00", day=3))
    saturday = insights.compute(db, salle.id, at("00:00", day=7), at("00:00", day=8), at("08:00", day=7))

    assert (tuesday["status"], tuesday["kpis"]["period_min"], saturday["status"]) == ("no_data", 0, "closed")
