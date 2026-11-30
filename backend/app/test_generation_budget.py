from datetime import timedelta
from uuid import uuid4

import pytest

from app.errors import DomainError
from app.models import GenerationBudget
from app.services import generation_budget
from app.test_reports import report_params


def test_company_lease_is_shared_and_other_companies_can_generate(db, session_factory, frozen_clock):
    with generation_budget.slot(db, "demo-a"):
        with session_factory() as other:
            with pytest.raises(DomainError) as error:
                with generation_budget.slot(other, "demo-a"):
                    pytest.fail("Concurrent generation admitted")
            assert error.value.code == "GENERATION_BUSY"
            with generation_budget.slot(other, "demo-b"):
                pass
    with generation_budget.slot(db, "demo-a"):
        pass


def test_quota_resets_after_an_hour_and_factual_reads_do_not_consume_it(db, frozen_clock, settings_env):
    settings_env(GENERATION_MAX_PER_HOUR="1")
    with generation_budget.slot(db, "demo-a"):
        pass
    with generation_budget.slot(db, "demo-a", count_attempt=False):
        pass
    with pytest.raises(DomainError) as error:
        with generation_budget.slot(db, "demo-a"):
            pass
    assert error.value.code == "GENERATION_LIMIT_REACHED"
    frozen_clock.now += timedelta(hours=1)
    with generation_budget.slot(db, "demo-a"):
        pass


def test_failed_generation_releases_lease_and_expired_owner_cannot_clear_successor(db, frozen_clock):
    with pytest.raises(RuntimeError):
        with generation_budget.slot(db, "demo-a"):
            raise RuntimeError("Provider failed")
    with generation_budget.slot(db, "demo-a"):
        db.expire_all()
        row = db.get(GenerationBudget, "demo-a")
        row.lease_token = uuid4()
        successor = row.lease_token
        row.lease_until = frozen_clock.now + timedelta(minutes=1)
        db.commit()
    db.expire_all()
    assert db.get(GenerationBudget, "demo-a").lease_token == successor
    frozen_clock.now += timedelta(minutes=2)
    with generation_budget.slot(db, "demo-a"):
        pass


def test_report_returns_explicit_limit_and_history_stays_accessible(client, claims, settings_env):
    claims["groups"] = ["facility-managers"]
    settings_env(GENERATION_MAX_PER_HOUR="1")
    assert client.post("/api/v1/reports/usage", params=report_params()).status_code == 200
    response = client.post("/api/v1/reports/usage", params=report_params())
    assert response.status_code == 429 and response.json()["detail"] == "GENERATION_LIMIT_REACHED"
    assert client.get("/api/v1/reports/history").status_code == 200


def test_room_count_and_extreme_insight_period_are_bounded(client, db, claims, settings_env):
    from app.testkit import make_space
    from app.models.enums import SpaceType
    claims["groups"] = ["facility-managers"]
    settings_env(REPORT_MAX_ROOMS="1")
    room = make_space(db, "A", SpaceType.MEETING_ROOM, 6, device=False)
    make_space(db, "B", SpaceType.MEETING_ROOM, 6, device=False)
    assert client.get("/api/v1/reports/usage", params=report_params()).json()["detail"] == "REPORT_ROOM_LIMIT_REACHED"
    response = client.get(f"/api/v1/spaces/{room.id}/insights", params={"from": "2020-01-01T00:00:00Z", "to": "2026-01-01T00:00:00Z"})
    assert response.status_code == 400
