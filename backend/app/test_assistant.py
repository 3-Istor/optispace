import json

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import AppUser, AssistantConversation, AssistantTurn
from app.models.enums import SpaceType
from app.services import assistant_tools as tools
from app.testkit import make_space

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
    for i in range(20):
        make_space(db, f"Salle numéro {i:02d}", ROOM, 6, device=False)

    out = tools.run(db, "demo-a", "company_insights", DAY, frozen_clock.now)

    assert len(out["spaces"]) == 20
    text = json.dumps(out)
    print("json size", len(text))
    assert "hourly" not in text and "no_shows" not in text
    assert len(text) < 8000


def test_tool_space_profile(db, frozen_clock):
    space = make_space(db, "Salle A", ROOM, 6, device=False)

    out = tools.run(db, "demo-a", "space_insights", {"space_id": str(space.id), **DAY}, frozen_clock.now)

    assert out["kpis"]["period_min"] and 0 < len(out["by_hour"]) <= 24
    assert {"hour", "occupied_min"} <= out["by_hour"][0].keys()


def test_tool_space_other_org(db, frozen_clock):
    other = make_space(db, "Salle B", ROOM, 6, device=False, organization="demo-b")

    out = tools.run(db, "demo-a", "space_insights", {"space_id": str(other.id), **DAY}, frozen_clock.now)

    assert out == {"error": "SPACE_NOT_FOUND"}


@pytest.mark.parametrize("name, args", [
    ("company_insights", {"from_date": "nope", "to_date": "2026-11-02"}),
    ("company_insights", {}),
    ("space_insights", {"space_id": "not-a-uuid", **DAY}),
    ("nothing", {}),
])
def test_tool_bad_args(db, frozen_clock, name, args):
    assert "error" in tools.run(db, "demo-a", name, args, frozen_clock.now)


def test_tool_period_limit(db, frozen_clock):
    space = make_space(db, "Salle A", ROOM, 6, device=False)
    long = {"from_date": "2026-08-01", "to_date": "2026-11-02"}  # 94 days

    assert tools.run(db, "demo-a", "company_insights", long, frozen_clock.now) == {"error": "INVALID_PERIOD"}
    assert tools.run(db, "demo-a", "space_insights", {"space_id": str(space.id), **long},
                     frozen_clock.now) == {"error": "INVALID_PERIOD"}
