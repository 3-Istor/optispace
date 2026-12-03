import json

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import AppUser, AssistantConversation, AssistantTurn
from app.models.enums import Presence, SpaceType
from app.services import assistant_tools as tools
from app.test_company import measure
from app.testkit import at, book, make_space

ROOM = SpaceType.MEETING_ROOM
DAY = {"from_date": "2026-11-02", "to_date": "2026-11-02"}


def test_turn_position_unique(db):
    user = AppUser(keycloak_sub="u1", organization="demo-a")
    db.add(user)
    db.flush()
    conversation = AssistantConversation(organization="demo-a", user_id=user.id)
    db.add(conversation)
    db.flush()
    for _ in range(2):
        db.add(AssistantTurn(conversation_id=conversation.id, position=1, question="q", answer="a", sources=[]))
    with pytest.raises(IntegrityError):
        db.flush()


def test_tool_list_spaces(db, frozen_clock):
    mine = make_space(db, "Salle A", ROOM, 6, device=False, floor=2, equipment=["écran"])
    make_space(db, "Salle B", ROOM, 6, device=False, organization="demo-b")
    make_space(db, "Salle C", ROOM, 6, device=False, is_active=False)

    out = tools.run(db, "demo-a", "list_spaces", {"organization": "demo-b"}, frozen_clock.now)

    assert out == {"spaces": [{"id": str(mine.id), "name": "Salle A", "type": "meeting_room", "capacity": 6,
                               "floor": 2, "equipment": ["écran"]}]}


def test_tool_company_slim(db, frozen_clock):
    for i in range(20):  # booked 4 h, used 1 h: the rules fire
        space = make_space(db, f"Salle numéro {i:02d}", ROOM, 6, device=False)
        book(db, space, at("09:00"), at("12:00" if i == 0 else "13:00"))  # the first: 1 h used of 3 h
        measure(db, space, Presence.PRESENT, at("09:00"), at("10:00"))
        measure(db, space, Presence.ABSENT, at("10:00"), at("18:00"))
    frozen_clock.now = at("18:01")

    out = tools.run(db, "demo-a", "company_insights", DAY, frozen_clock.now)
    month = tools.run(db, "demo-a", "company_insights", {"from_date": "2026-10-04", "to_date": "2026-11-02"},
                      frozen_clock.now)

    row = dict(zip(out["spaces"]["columns"], out["spaces"]["rows"][0]))
    assert row["used_pct"] == 33.3
    assert all(round(v, 1) == v for r in out["spaces"]["rows"] for v in r if isinstance(v, float))
    assert len(json.dumps(month)) < 8000
    assert len(out["spaces"]["rows"]) == 20 and len(out["spaces"]["rows"][0]) == len(out["spaces"]["columns"])
    assert len(out["recommendations"]) == 8 and all("space_id" not in r for r in out["recommendations"])
    text = json.dumps(out)
    assert "hourly" not in text and "no_shows" not in text
    assert len(text) < 8000


def test_tool_space_profile(db, frozen_clock):
    space = make_space(db, "Salle A", ROOM, 6, device=False)
    book(db, space, at("09:00"), at("11:00"))
    measure(db, space, Presence.PRESENT, at("09:00"), at("11:00"))
    frozen_clock.now = at("18:01")

    out = tools.run(db, "demo-a", "space_insights", {"space_id": str(space.id), **DAY}, frozen_clock.now)

    assert [(h["hour"], h["occupied_min"]) for h in out["by_hour"]] == [(9, 60), (10, 60)]  # closed hours skipped


def test_tool_space_other_org(db, frozen_clock):
    other = make_space(db, "Salle B", ROOM, 6, device=False, organization="demo-b")

    out = tools.run(db, "demo-a", "space_insights", {"space_id": str(other.id), **DAY}, frozen_clock.now)

    assert out == {"error": "SPACE_NOT_FOUND"}


@pytest.mark.parametrize("name, args, code", [
    ("company_insights", {"from_date": "nope", "to_date": "2026-11-02"}, "INVALID_ARGS"),
    ("company_insights", {}, "INVALID_ARGS"),
    ("space_insights", {"space_id": "not-a-uuid", **DAY}, "INVALID_ARGS"),
    ("nothing", {}, "UNKNOWN_TOOL"),
])
def test_tool_bad_args(db, frozen_clock, name, args, code):
    assert tools.run(db, "demo-a", name, args, frozen_clock.now) == {"error": code}


def test_tool_period_limit(db, frozen_clock):
    space = make_space(db, "Salle A", ROOM, 6, device=False)
    long = {"from_date": "2026-08-01", "to_date": "2026-11-02"}  # 94 days

    assert tools.run(db, "demo-a", "company_insights", long, frozen_clock.now) == {"error": "INVALID_PERIOD"}
    assert tools.run(db, "demo-a", "space_insights", {"space_id": str(space.id), **long},
                     frozen_clock.now) == {"error": "INVALID_PERIOD"}
