from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.errors import DomainError
from app.models.enums import SpaceType
from app.schemas.ai import Draft, SearchCriteria
from app.testkit import make_space

FM = ["facility-managers"]


@pytest.fixture(autouse=True)
def key(settings_env):
    settings_env(ANTHROPIC_API_KEY="test-key")


def fake_ask(monkeypatch, result):
    """Patches the single Anthropic call; returns what it was called with."""
    seen = {}

    def ask(model, content, out, **kwargs):
        seen.update(model=model, content=content, out=out)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr("app.services.ai.ask", ask)
    return seen


def criteria(**fields):
    return SearchCriteria(**{"type": None, "capacity": None, "equipment": [], "date": None, "time": None,
                             "duration_min": None, **fields})


def test_ai_unavailable_without_key(client, claims, settings_env):
    settings_env(ANTHROPIC_API_KEY="")
    claims["groups"] = FM
    r = client.post("/api/v1/ai/search", json={"text": "une salle"})
    assert (r.status_code, r.json()) == (503, {"detail": "AI_UNAVAILABLE"})
    r = client.post("/api/v1/ai/space-draft", json={"image": "abc"})
    assert (r.status_code, r.json()) == (503, {"detail": "AI_UNAVAILABLE"})


def test_search_keeps_known_equipment_and_reports_the_rest(client, db, monkeypatch):
    make_space(db, "Salle 1", SpaceType.MEETING_ROOM, 6, equipment=["Écran", "Tableau blanc"])
    fake_ask(monkeypatch, criteria(type="meeting_room", capacity=3, equipment=["écran", "Climatisation"],
                                   date="2026-11-03", time="14:00", duration_min=60))
    body = client.post("/api/v1/ai/search", json={"text": "salle avec TV"}).json()
    assert body["equipment"] == ["Écran"]
    assert body["unmatched"] == ["Climatisation"]
    assert body["capacity"] == 3
    assert body["date"] == "2026-11-03"


def test_search_gives_the_paris_date_to_the_model(client, db, frozen_clock, monkeypatch):
    frozen_clock.now = datetime(2026, 11, 2, 23, 30, tzinfo=timezone.utc)
    make_space(db, "Salle 1", SpaceType.MEETING_ROOM, 6, equipment=["Tableau blanc"])
    seen = fake_ask(monkeypatch, criteria())
    assert client.post("/api/v1/ai/search", json={"text": "demain"}).status_code == 200
    text = seen["content"][0]["text"]
    assert "2026-11-03" in text and "Tableau blanc" in text
    assert seen["model"] == "claude-haiku-5-5"


def test_search_drops_an_invalid_date(client, monkeypatch):
    fake_ask(monkeypatch, criteria(date="demain", time="25:99"))
    body = client.post("/api/v1/ai/search", json={"text": "demain"}).json()
    assert body["date"] is None and body["time"] is None


def test_search_normalizes_dates_and_times(client, monkeypatch):
    fake_ask(monkeypatch, criteria(date="20261103", time="14"))
    body = client.post("/api/v1/ai/search", json={"text": "x"}).json()
    assert (body["date"], body["time"]) == ("2026-11-03", "14:00")
    fake_ask(monkeypatch, criteria(date="2026-11-03", time="25:99"))
    body = client.post("/api/v1/ai/search", json={"text": "x"}).json()
    assert (body["date"], body["time"]) == ("2026-11-03", None)


def test_search_matches_equipment_without_accents(client, db, monkeypatch):
    make_space(db, "Salle 1", SpaceType.MEETING_ROOM, 6, equipment=["Écran"])
    fake_ask(monkeypatch, criteria(equipment=["ecran"]))
    assert client.post("/api/v1/ai/search", json={"text": "x"}).json()["equipment"] == ["Écran"]


def test_space_draft_is_for_facility_managers(client, monkeypatch):
    fake_ask(monkeypatch, RuntimeError("never"))
    assert client.post("/api/v1/ai/space-draft", json={"image": "abc"}).status_code == 403


def test_space_draft_rejects_an_oversized_photo(client, claims, monkeypatch):
    claims["groups"] = FM
    seen = fake_ask(monkeypatch, RuntimeError("never"))
    assert client.post("/api/v1/ai/space-draft", json={"image": "a" * 5_600_001}).status_code == 422
    assert client.post("/api/v1/ai/space-draft", json={"image": "abc", "equipment": ["x" * 51]}).status_code == 422
    assert not seen


@pytest.mark.parametrize("asked, clamped", [(200, 50), (0, 1)])
def test_space_draft_clamps_capacity(client, claims, monkeypatch, asked, clamped):
    claims["groups"] = FM
    seen = fake_ask(monkeypatch, Draft(type="meeting_room", capacity=asked, equipment=["Écran"], description="Belle salle."))
    r = client.post("/api/v1/ai/space-draft", json={"image": "abc", "equipment": ["Écran"]})
    assert r.status_code == 200 and r.json()["capacity"] == clamped
    assert seen["model"] == "claude-sonnet-5-5"
    assert seen["content"][0]["type"] == "image"


def test_ai_failure_is_a_502(client, monkeypatch):
    fake_ask(monkeypatch, DomainError(502, "AI_FAILED"))
    r = client.post("/api/v1/ai/search", json={"text": "une salle"})
    assert (r.status_code, r.json()) == (502, {"detail": "AI_FAILED"})


def test_invalid_model_json_is_a_502(client, monkeypatch):
    class Messages:
        def parse(self, **kwargs):
            SearchCriteria.model_validate_json('{"type": "meeting_')  # what the SDK does on a cut reply

    monkeypatch.setattr("app.services.ai.anthropic.Anthropic", lambda **kw: SimpleNamespace(messages=Messages()))
    r = client.post("/api/v1/ai/search", json={"text": "une salle"})
    assert (r.status_code, r.json()) == (502, {"detail": "AI_FAILED"})
