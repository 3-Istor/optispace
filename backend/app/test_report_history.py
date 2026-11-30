import base64
from uuid import uuid4

import httpx
import pytest

from app.models.enums import SpaceType
from app.test_insights import j01
from app.test_reports import report_params
from app.testkit import at, make_space


def generate(client, db, claims, frozen_clock):
    claims["groups"] = ["facility-managers"]
    frozen_clock.now = at("18:00", day=3)
    room = make_space(db, "Report room", SpaceType.MEETING_ROOM, 6, device=False)
    j01(db, room)
    response = client.post("/api/v1/reports/usage", params=report_params())
    assert response.status_code == 200
    return response.json()


def test_history_reopens_exact_snapshot_and_pdf_without_provider_or_recalculation(client, db, claims, frozen_clock, monkeypatch):
    report = generate(client, db, claims, frozen_clock)
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: pytest.fail("History must not call a provider"))
    path = f"/api/v1/reports/history/{report['report_id']}"
    listing = client.get("/api/v1/reports/history?limit=1").json()
    assert listing["items"][0]["id"] == report["report_id"] and listing["has_more"] is False
    reopened = client.get(path).json()
    assert reopened.pop("decision_history") == []
    pdf = base64.b64decode(report.pop("pdf_base64"))
    assert reopened == report
    response = client.get(path + "/pdf")
    assert response.content == pdf and response.headers["content-type"] == "application/pdf"


def test_decisions_are_append_only_and_never_rewrite_snapshot_or_pdf(client, db, claims, frozen_clock):
    report = generate(client, db, claims, frozen_clock)
    path = f"/api/v1/reports/history/{report['report_id']}"
    action = report["eligible_actions"][0]["id"]
    for status, note in [("retained", "Vérifier le capteur."), ("dismissed", "Vérification déjà réalisée.")]:
        response = client.post(path + "/decisions", json=dict(action_id=action, status=status, note=note))
        assert response.status_code == 201
    history = client.get(path).json().pop("decision_history")
    assert [entry["status"] for entry in history] == ["dismissed", "retained"]
    assert client.get(path + "/pdf").content == base64.b64decode(report["pdf_base64"])
    assert client.get(path).json()["facts_revision"] == report["facts_revision"]
    assert client.post(path + "/decisions", json=dict(action_id="invented", status="retained", note="Vérifier.")).status_code == 400
    assert client.post(path + "/decisions", json=dict(action_id=action, status="execute", note="Vérifier.")).status_code == 422
    assert client.post(path + "/decisions", json=dict(action_id=action, status="retained", note="  ")).status_code == 422


def test_all_history_endpoints_enforce_role_and_tenant(client, db, claims, frozen_clock):
    report = generate(client, db, claims, frozen_clock)
    path = f"/api/v1/reports/history/{report['report_id']}"
    decision = dict(action_id=report["eligible_actions"][0]["id"], status="pending", note="À examiner.")
    claims["groups"] = []
    for endpoint in ("/api/v1/reports/history", path, path + "/pdf"):
        assert client.get(endpoint).status_code == 403
    assert client.post(path + "/decisions", json=decision).status_code == 403
    claims["groups"] = ["facility-managers"]
    claims["organization"] = ["demo-b"]
    assert client.get("/api/v1/reports/history").json()["items"] == []
    for endpoint in (path, path + "/pdf"):
        assert client.get(endpoint).status_code == 404
    assert client.post(path + "/decisions", json=decision).status_code == 404


def test_history_pagination_and_invalid_identifiers(client, db, claims):
    claims["groups"] = ["facility-managers"]
    for _ in range(3):
        assert client.post("/api/v1/reports/usage", params=report_params()).status_code == 200
    first = client.get("/api/v1/reports/history?limit=2").json()
    second = client.get("/api/v1/reports/history?limit=2&offset=2").json()
    assert len(first["items"]) == 2 and first["has_more"] is True
    assert len(second["items"]) == 1 and second["has_more"] is False
    assert not {r["id"] for r in first["items"]} & {r["id"] for r in second["items"]}
    assert client.get(f"/api/v1/reports/history/{uuid4()}").status_code == 404
