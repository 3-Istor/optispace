import pytest


@pytest.fixture(autouse=True)
def as_fm(claims):
    claims["groups"] = ["facility-managers"]


def test_opening_hours_defaults(client):
    s = client.get("/api/v1/settings").json()
    assert (s["open_hour"], s["close_hour"], s["open_days"]) == (9, 18, "12345")


def test_opening_hours_patch(client):
    body = {"open_hour": 8, "close_hour": 20, "open_days": "123456"}
    assert client.patch("/api/v1/settings", json=body).status_code == 200
    s = client.get("/api/v1/settings").json()
    assert {k: s[k] for k in body} == body


@pytest.mark.parametrize("body", [
    {"open_hour": 18, "close_hour": 9},
    {"open_hour": 20},  # against the stored close_hour
    {"open_days": ""},
    {"open_days": "18"},
    {"open_days": "112"},
    {"close_hour": 25},
])
def test_opening_hours_invalid(client, body):
    assert client.patch("/api/v1/settings", json=body).status_code == 422
