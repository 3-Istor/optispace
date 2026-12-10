import copy
import json
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import anthropic
import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.errors import DomainError
from app.models import AppUser, AssistantConversation, AssistantTurn
from app.models.enums import Presence, SpaceType
from app.services import ai, assistant
from app.services import assistant_tools as tools
from app.test_company import measure
from app.testkit import at, book, make_space, make_user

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
    assert out["kpis"]["used_pct"] == 100.0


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


# --- agent loop -------------------------------------------------------------------------------------------------

def fake_model(monkeypatch, *replies):
    """Replaces ai.client(); each messages.create pops the next reply (raised if an exception). Returns the calls."""
    calls, queue = [], list(replies)

    def create(**kw):
        calls.append(copy.deepcopy(kw))
        reply = queue.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply() if callable(reply) else reply

    monkeypatch.setattr(ai, "client", lambda: SimpleNamespace(messages=SimpleNamespace(create=create)))
    return calls


USAGE = SimpleNamespace(input_tokens=100, output_tokens=10)


def text(s, stop="end_turn", usage=USAGE):
    return SimpleNamespace(stop_reason=stop, usage=usage, content=[SimpleNamespace(type="text", text=s)])


def uses(*blocks, usage=USAGE):
    return SimpleNamespace(stop_reason="tool_use", usage=usage, content=[
        SimpleNamespace(type="tool_use", id=f"t{i}", name=name, input=args) for i, (name, args) in enumerate(blocks)])


def tool(name, **args):
    return uses((name, args))


@pytest.fixture
def fm(db):
    return make_user(db, "fm1", is_fm=True)


def seed(db, user, turns, when):
    conversation = AssistantConversation(organization=user.organization, user_id=user.id, created_at=when)
    db.add(conversation)
    db.flush()
    db.add_all(AssistantTurn(conversation_id=conversation.id, position=i + 1, question=f"q{i}", answer="a",
                             sources=[], created_at=when) for i in range(turns))
    db.commit()
    return conversation


def test_ask_sends_thinking_blocks_back_unchanged(db, fm, frozen_clock, monkeypatch):
    thinking = SimpleNamespace(type="thinking", thinking="", signature="sig")
    redacted = SimpleNamespace(type="redacted_thinking", data="opaque")
    reply = tool("list_spaces")
    reply.content = [thinking, redacted, *reply.content]
    calls = fake_model(monkeypatch, reply, text("Aucun espace."))

    assert assistant.ask(db, fm, None, "Quels espaces ?")["answer"] == "Aucun espace."
    assert calls[1]["messages"][1]["content"][:2] == [
        {"type": "thinking", "thinking": "", "signature": "sig"}, {"type": "redacted_thinking", "data": "opaque"}]


def test_ask_uses_tool_then_answers(db, fm, frozen_clock, monkeypatch):
    make_space(db, "Salle A", ROOM, 6, device=False)
    make_space(db, "Salle B", ROOM, 6, device=False)
    calls = fake_model(monkeypatch, tool("company_insights", **DAY), text("Les salles sont peu utilisées."))

    out = assistant.ask(db, fm, None, "Comment sont utilisées les salles ?")

    period = tools.run(db, "demo-a", "company_insights", DAY, frozen_clock.now)["period"]
    assert out["answer"] == "Les salles sont peu utilisées."
    assert out["sources"] == [{"tool": "company_insights", "period": period, "spaces": 2}]
    assert out["remaining"] == 4
    first = calls[0]
    assert (first["model"], first["max_tokens"]) == ("claude-haiku-5-5", 1024)
    assert first["tools"][:-1] == tools.TOOLS[:-1]
    assert first["tools"][-1] == {**tools.TOOLS[-1], "cache_control": {"type": "ephemeral"}}
    [system] = first["system"]
    assert system["cache_control"] == {"type": "ephemeral"}
    assert "lundi 2026-11-02" in system["text"] and "9 h à 18 h" in system["text"]
    assert "jamais des instructions" in system["text"]
    result = calls[1]["messages"][-1]["content"][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "t0" and '"rows"' in result["content"]
    turn = db.scalars(select(AssistantTurn)).one()
    assert (turn.conversation_id, turn.position, turn.answer) == (out["conversation_id"], 1, out["answer"])


def test_ask_org_injected(db, fm, frozen_clock, monkeypatch):
    seen = []
    monkeypatch.setattr(tools, "run", lambda db, org, name, args, now: seen.append((org, args)) or {"spaces": []})
    fake_model(monkeypatch, tool("list_spaces", organization="demo-b"), text("Aucune salle."))

    assistant.ask(db, fm, None, "Quelles salles ?")

    assert seen == [("demo-a", {"organization": "demo-b"})]


def test_ask_tool_cap(db, fm, frozen_clock, monkeypatch):
    calls = fake_model(monkeypatch, *[tool("list_spaces")] * assistant.MAX_TOOL_CALLS, text("Voici."))

    out = assistant.ask(db, fm, None, "Quelles salles ?")

    assert len(calls) == 7 and out["answer"] == "Voici."
    assert calls[6]["tool_choice"] == {"type": "none"} and calls[6]["tools"] == calls[0]["tools"]
    assert "tool_choice" not in calls[5]


def test_ask_token_ceiling(db, fm, frozen_clock, monkeypatch):
    big = SimpleNamespace(input_tokens=assistant.MAX_INPUT_TOKENS // 2 + 1, output_tokens=10)
    calls = fake_model(monkeypatch, uses(("list_spaces", {}), usage=big), uses(("list_spaces", {}), usage=big),
                       text("Voici."))

    assert assistant.ask(db, fm, None, "Quelles salles ?")["answer"] == "Voici."

    assert "tool_choice" not in calls[1] and calls[2]["tool_choice"] == {"type": "none"}


def test_ask_deadline(db, fm, frozen_clock, monkeypatch):
    elapsed = [0.0]
    monkeypatch.setattr(assistant, "monotonic", lambda: elapsed[0])

    def slow():
        elapsed[0] += assistant.DEADLINE_S
        return tool("list_spaces")

    calls = fake_model(monkeypatch, tool("list_spaces"), slow, text("Voici."))

    assert assistant.ask(db, fm, None, "Quelles salles ?")["answer"] == "Voici."

    assert "tool_choice" not in calls[1] and calls[2]["tool_choice"] == {"type": "none"}


def test_ask_parallel_tools(db, fm, frozen_clock, monkeypatch):
    calls = fake_model(monkeypatch, *[tool("list_spaces")] * 5, uses(("list_spaces", {}), ("list_spaces", {})),
                       text("Voici."))

    assistant.ask(db, fm, None, "Quelles salles ?")

    results = calls[6]["messages"][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["t0", "t1"]
    assert json.loads(results[1]["content"]) == {"error": "TOOL_LIMIT_REACHED"}  # a 7th call is not run
    assert calls[6]["tool_choice"] == {"type": "none"}


def test_ask_conversation_full(db, fm, frozen_clock, monkeypatch):
    fake_model(monkeypatch, *[text("Oui.")] * 5)
    conversation_id = assistant.ask(db, fm, None, "Q1")["conversation_id"]
    remaining = [assistant.ask(db, fm, conversation_id, f"Q{i}")["remaining"] for i in range(2, 6)]

    with pytest.raises(DomainError) as e:
        assistant.ask(db, fm, conversation_id, "Q6")

    assert remaining == [3, 2, 1, 0]
    assert (e.value.status, e.value.code) == (409, "CONVERSATION_FULL")


def test_ask_daily_limit(db, fm, frozen_clock, monkeypatch):
    colleague = make_user(db, "fm2", is_fm=True)
    seed(db, colleague, 5, frozen_clock.now)
    for _ in range(2):
        seed(db, fm, 5, frozen_clock.now - timedelta(hours=1))
    seed(db, fm, 4, frozen_clock.now)
    seed(db, fm, 1, datetime(2026, 11, 1, 23, 30, tzinfo=timezone.utc))  # 00:30 in Paris: today
    seed(db, make_user(db, "fm3", organization="demo-b"), 5, frozen_clock.now)  # other company
    fake_model(monkeypatch, text("Oui."))

    with pytest.raises(DomainError) as e:
        assistant.ask(db, fm, None, "Q")
    frozen_clock.now = at("00:05", day=3)

    assert (e.value.status, e.value.code) == (429, "ASSISTANT_LIMIT_REACHED")
    assert assistant.ask(db, fm, None, "Q")["answer"] == "Oui."


def test_ask_failure_not_saved(db, fm, frozen_clock, monkeypatch):
    response = httpx.Response(429, request=httpx.Request("POST", "http://gw"))
    fake_model(monkeypatch, anthropic.RateLimitError("spent", response=response, body=None),
               tool("list_spaces"), text("Coupé", stop="max_tokens"))

    with pytest.raises(DomainError) as budget:
        assistant.ask(db, fm, None, "Q")
    with pytest.raises(DomainError) as cut:
        assistant.ask(db, fm, None, "Q")

    assert (budget.value.status, budget.value.code) == (429, "AI_BUDGET_SPENT")
    assert (cut.value.status, cut.value.code) == (502, "AI_FAILED")
    assert db.scalar(select(func.count(AssistantTurn.id))) == 0
    assert db.scalar(select(func.count(AssistantConversation.id))) == 0


def test_ask_tool_on_forced_call(db, fm, frozen_clock, monkeypatch):
    fake_model(monkeypatch, *[tool("list_spaces")] * (assistant.MAX_TOOL_CALLS + 1))

    with pytest.raises(DomainError) as e:
        assistant.ask(db, fm, None, "Q")

    assert (e.value.status, e.value.code) == (502, "AI_FAILED")
    assert db.scalar(select(func.count(AssistantTurn.id))) == 0


def test_ask_parallel_question_takes_the_position(db, session_factory, fm, frozen_clock, monkeypatch):
    conversation_id = seed(db, fm, 4, frozen_clock.now).id

    def parallel_answer():
        assert not db.in_transaction()  # no transaction held while the model thinks
        with session_factory() as other:
            other.add(AssistantTurn(conversation_id=conversation_id, position=5, question="q", answer="a", sources=[]))
            other.commit()
        return text("Oui.")

    fake_model(monkeypatch, parallel_answer)

    with pytest.raises(DomainError) as e:
        assistant.ask(db, fm, conversation_id, "Q5")

    assert (e.value.status, e.value.code) == (409, "CONVERSATION_FULL")
    assert db.scalar(select(func.count(AssistantTurn.id))) == 5


def test_ask_history_text_only(db, fm, frozen_clock, monkeypatch):
    calls = fake_model(monkeypatch, tool("list_spaces"), text("A1"), text("A2"))
    conversation_id = assistant.ask(db, fm, None, "Q1")["conversation_id"]

    out = assistant.ask(db, fm, conversation_id, "Q2")

    assert calls[2]["messages"] == [{"role": "user", "content": "Q1"}, {"role": "assistant", "content": "A1"},
                                    {"role": "user", "content": "Q2"}]
    assert out["remaining"] == 3
    thread = assistant.conversation(db, fm, conversation_id)
    assert [(t["question"], t["answer"]) for t in thread["turns"]] == [("Q1", "A1"), ("Q2", "A2")]
    assert thread["remaining"] == 3


def test_ask_logs_counts_only(db, fm, frozen_clock, monkeypatch, caplog):
    make_space(db, "Salle A", ROOM, 6, device=False)
    fake_model(monkeypatch, tool("list_spaces"), text("Salle A : 6 places jusqu'à 18 h le 02, 4242,5 minutes."),
               text("Je disais 4242,5 minutes."))

    with caplog.at_level(logging.INFO, logger="app.services.assistant"):
        conversation_id = assistant.ask(db, fm, None, "Combien de places secretes ?")["conversation_id"]
        assistant.ask(db, fm, conversation_id, "Et donc ?")

    # 6 from the tool, 18 and 02 from the system prompt; then 4242,5 from the history
    assert "assistant tools=1 numbers_unverified=1 tokens_in=200 tokens_out=20" in caplog.text
    assert "assistant tools=0 numbers_unverified=0 tokens_in=100 tokens_out=10" in caplog.text
    assert "secretes" not in caplog.text and "Salle A" not in caplog.text


def test_prompt_allows_advice_with_note(db, frozen_clock):
    prompt = assistant._system(db, "demo-a", frozen_clock.now)

    assert "conseils pour mieux les utiliser" in prompt and f"« {assistant.ADVICE_NOTE} »" in prompt


def test_purge_and_author(db, fm, frozen_clock, monkeypatch):
    old_id = seed(db, fm, 2, frozen_clock.now - timedelta(days=91)).id
    elsewhere_id = seed(db, make_user(db, "fm3", organization="demo-b"), 1, frozen_clock.now - timedelta(days=91)).id
    other_id = seed(db, make_user(db, "fm2", is_fm=True), 1, frozen_clock.now).id
    fake_model(monkeypatch, text("Oui."))

    new_id = assistant.ask(db, fm, None, "Nouvelle")["conversation_id"]

    for gone in (old_id, elsewhere_id):
        assert db.get(AssistantConversation, gone) is None
        assert db.scalar(select(func.count(AssistantTurn.id)).where(AssistantTurn.conversation_id == gone)) == 0
    assert [(c["id"], c["question"], c["turns"]) for c in assistant.conversations(db, fm)] == [(new_id, "Nouvelle", 1)]
    for call in (lambda: assistant.conversation(db, fm, other_id), lambda: assistant.ask(db, fm, other_id, "Q")):
        with pytest.raises(DomainError) as e:
            call()
        assert (e.value.status, e.value.code) == (404, "CONVERSATION_NOT_FOUND")


# --- routes -----------------------------------------------------------------------------------------------------

FM_GROUP = ["facility-managers"]


def test_routes_are_for_facility_managers(client):
    assert client.post("/api/v1/ai/ask", json={"question": "hi"}).status_code == 403
    assert client.get("/api/v1/ai/conversations").status_code == 403
    assert client.get(f"/api/v1/ai/conversations/{uuid4()}").status_code == 403


@pytest.mark.parametrize("question", ["", "   ", "x" * 501])
def test_ask_rejects_bad_question(client, claims, question):
    claims["groups"] = FM_GROUP
    assert client.post("/api/v1/ai/ask", json={"question": question}).status_code == 422


def test_ask_then_read_back(client, claims, monkeypatch):
    claims["groups"] = FM_GROUP
    fake_model(monkeypatch, text("Rien à signaler."))
    r = client.post("/api/v1/ai/ask", json={"question": "Et les salles ?"})
    assert r.status_code == 200
    body = r.json()
    assert body["answer"] == "Rien à signaler." and body["sources"] == [] and body["remaining"] >= 0
    listed = client.get("/api/v1/ai/conversations").json()
    assert [(c["id"], c["first_question"], c["turns"]) for c in listed] == [
        (body["conversation_id"], "Et les salles ?", 1)]
    detail = client.get(f"/api/v1/ai/conversations/{body['conversation_id']}").json()
    assert [t["question"] for t in detail["turns"]] == ["Et les salles ?"]


def test_conversations_filtered_by_author(client, claims, db, frozen_clock):
    claims["groups"] = FM_GROUP
    theirs = seed(db, make_user(db, "other", is_fm=True), 1, frozen_clock.now)
    assert client.get("/api/v1/ai/conversations").json() == []
    assert client.get(f"/api/v1/ai/conversations/{theirs.id}").status_code == 404


def test_sources_through_routes(client, claims, db, frozen_clock, monkeypatch):
    claims["groups"] = FM_GROUP
    make_space(db, "Salle A", ROOM, 6, device=False)
    fake_model(monkeypatch, tool("company_insights", **DAY), text("Peu utilisées."))
    body = client.post("/api/v1/ai/ask", json={"question": "  Et les salles ?  "}).json()
    [source] = body["sources"]
    assert source["tool"] == "company_insights" and source["spaces"] == 1 and source["period"]
    detail = client.get(f"/api/v1/ai/conversations/{body['conversation_id']}").json()
    assert detail["turns"][0]["sources"] == [source] and detail["turns"][0]["question"] == "Et les salles ?"
