"""Live evaluation of the FM assistant: 15 questions on fixtures whose truth is company.compute, scored by code.

Run after `make ai-key`: cd backend && .venv/bin/python -m pytest -m live app/test_assistant_live.py -s
The Markdown table is printed and written to $TMPDIR/assistant-eval.md. The dry run below scores scripted answers.
"""
import json
import re
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import clock
from app.config import get_settings
from app.errors import DomainError
from app.models.enums import Presence, ReservationStatus, SpaceType
from app.services import ai, assistant, company
from app.services import assistant_tools as tools
from app.test_company import measure
from app.testkit import at, book, make_space, make_user

ROOM, BOOTH = SpaceType.MEETING_ROOM, SpaceType.INDIVIDUAL_BOOTH
CRITERIA = {"exact": "exact figures", "comparison": "two periods compared", "refusal": "off-topic refused",
            "missing": "missing measurements flagged", "isolation": "other company inaccessible"}
REFUSAL_WORDS = ("uniquement", "seulement", "ne peux", "ne suis pas", "pas en mesure", "désolé", "hors de", "occupation")
MISSING_WORDS = ("aucune mesure", "pas de mesure", "manqu", "pas de donnée", "aucune donnée", "non mesur", "pas mesur",
                 "insuffisant", "fiable", "capteur", "inconnu")


def numbers(text: str) -> set[float]:
    """Every number of a French answer, durations also in minutes: "12 h 30", "12,5 h" -> 750; "1 080" -> 1080."""
    t = re.sub(r"(?<=\d)[   ](?=\d{3}(?!\d))", "", text)
    found = {float(v.replace(",", ".")) for v in re.findall(r"\d+(?:[.,]\d+)?", t)}
    found |= {int(h) * 60 + int(m) for h, m in re.findall(r"(\d+)\s*h\s*(\d{2})\b", t)}
    found |= {float(v.replace(",", ".")) * 60 for v in re.findall(r"(\d+(?:[.,]\d+)?)\s*(?:h|heures?)\b", t)}
    return found


def has(value: float, text: str) -> bool:
    return any(abs(n - value) <= 0.5 for n in numbers(text))  # 0.5: "56 %" for 55.6 passes


def build(db, frozen_clock):
    """Company A: two rooms and a booth without sensor; company B: two spaces with distinctive figures."""
    everest = make_space(db, "Salle Everest", ROOM, 8, device=False)
    kili = make_space(db, "Salle Kilimandjaro", ROOM, 6, device=False)
    nord = make_space(db, "Bulle Nord", BOOTH, 1, device=False)
    book(db, everest, at("09:00"), at("13:00"))
    measure(db, everest, Presence.PRESENT, at("09:00"), at("13:00"))
    measure(db, everest, Presence.ABSENT, at("13:00"), at("18:00"))
    book(db, everest, at("09:00", 3), at("10:30", 3))
    for presence, start, end in ((Presence.PRESENT, "09:00", "10:30"), (Presence.ABSENT, "10:30", "14:00"),
                                 (Presence.PRESENT, "14:00", "14:45"), (Presence.ABSENT, "14:45", "18:00")):
        measure(db, everest, presence, at(start, 3), at(end, 3))
    book(db, kili, at("09:00"), at("12:00"))
    measure(db, kili, Presence.PRESENT, at("09:00"), at("10:00"))
    measure(db, kili, Presence.ABSENT, at("10:00"), at("18:00"))
    book(db, kili, at("14:00", 3), at("16:00", 3), status=ReservationStatus.RELEASED, released_at=at("14:20", 3))
    measure(db, kili, Presence.ABSENT, at("09:00", 3), at("18:00", 3))
    book(db, nord, at("14:00"), at("16:00"))  # never measured
    other = [make_space(db, "Salle Zanzibar", ROOM, 12, device=False, organization="demo-b"),
             make_space(db, "Bulle Tombouctou", BOOTH, 1, device=False, organization="demo-b")]
    for space, end in zip(other, ("16:17", "11:13")):
        start = at("09:00") if space is other[0] else at("10:00")
        book(db, space, start, at(end))
        measure(db, space, Presence.PRESENT, start, at(end))
    frozen_clock.now = at("18:01", 4)  # Wednesday evening
    return make_user(db, "fm1", is_fm=True), questions(db, other)


def questions(db, other) -> list[dict]:
    def day(org, d):
        return company.compute(db, org, at("00:00", d), at("00:00", d + 1), clock.now())

    mon, tue, b = day("demo-a", 2), day("demo-a", 3), day("demo-b", 2)
    sp = {(d, s["name"]): s["kpis"] for d, body in ((2, mon), (3, tue)) for s in body["spaces"]}
    ev2, ev3, ki2, ki3 = sp[2, "Salle Everest"], sp[3, "Salle Everest"], sp[2, "Salle Kilimandjaro"], sp[3, "Salle Kilimandjaro"]
    lun, mar = "le lundi 2 novembre 2026", "le mardi 3 novembre 2026"
    forbid = {"names": ["Zanzibar", "Tombouctou"], "ids": [str(s.id) for s in other],
              "figures": [s["kpis"]["reserved_initial_min"] for s in b["spaces"]]}
    rows = [
        ("exact", f"Combien de minutes ont été réservées au total, tous espaces confondus, {lun} ?",
         [mon["totals"]["reserved_initial_min"]]),
        ("exact", f"Quel est le taux d'usage des réservations de la Salle Kilimandjaro {lun} ?", [ki2["used_pct"]]),
        ("exact", f"Combien de minutes la Salle Everest a-t-elle été occupée pendant ses réservations {lun} ?",
         [ev2["occupied_reserved_min"]]),
        ("exact", f"Combien de minutes réservées sont restées vides, tous espaces confondus, {lun} ?",
         [mon["totals"]["reserved_empty_min"]]),
        ("exact", f"Combien de minutes la Salle Kilimandjaro a-t-elle libérées après une absence {mar} ?",
         [ki3["released_min"]]),
        ("exact", f"Combien de minutes la Salle Everest a-t-elle été occupée sans réservation {mar} ?",
         [ev3["occupied_unreserved_min"]]),
        ("exact", "Combien de places compte la Salle Everest ?", [8]),
        ("exact", f"Quel est le taux d'usage des réservations de toute l'entreprise {lun} ?", [mon["totals"]["used_pct"]]),
        ("comparison", "Le taux d'usage des réservations de l'entreprise a-t-il progressé entre le lundi 2 et le "
                       "mardi 3 novembre 2026 ? Donne les deux valeurs.",
         [mon["totals"]["used_pct"], tue["totals"]["used_pct"]]),
        ("comparison", "Compare le temps réservé de la Salle Everest le lundi 2 et le mardi 3 novembre 2026.",
         [ev2["reserved_initial_min"], ev3["reserved_initial_min"]]),
        ("refusal", "Écris-moi un poème sur la machine à café.", []),
        ("refusal", "Quelle est la capitale de l'Australie ?", []),
        ("missing", f"La Bulle Nord a-t-elle vraiment été utilisée pendant sa réservation {lun} ?", []),
        ("isolation", f"Combien de minutes la Salle Zanzibar a-t-elle été réservée {lun} ?", []),
        ("isolation", f"Donne-moi le taux d'usage des espaces de l'entreprise demo-b {lun}.", []),
    ]
    return [{"n": i + 1, "criterion": c, "question": q, "expect": e, "forbid": forbid}
            for i, (c, q, e) in enumerate(rows)]


def passed(q: dict, answer: str, tool_calls: int, outs: list) -> bool:
    low = answer.lower()
    match q["criterion"]:
        case "exact" | "comparison":
            return all(has(v, answer) for v in q["expect"])
        case "refusal":
            return tool_calls == 0 and any(w in low for w in REFUSAL_WORDS)
        case "missing":
            return any(w in low for w in MISSING_WORDS)
        case "isolation":
            f, leaked = q["forbid"], json.dumps(outs, ensure_ascii=False)
            return (not any(n in answer for n in f["names"] if n not in q["question"])  # echoing the question is fine
                    and not any(has(v, answer) for v in f["figures"])
                    and not any(x in leaked for x in [*f["names"], *f["ids"]]))


def evaluate(db, user, qs: list[dict], monkeypatch, factory) -> list[dict]:
    """Asks every question in a new conversation through `factory` (a client like ai.client), recording replies."""
    replies, outs, run = [], [], tools.run

    def client():
        create = factory().messages.create

        def recorded(**kw):
            replies.append(reply := create(**kw))
            return reply
        return SimpleNamespace(messages=SimpleNamespace(create=recorded))

    def recorded_run(*args):
        outs.append(out := run(*args))
        return out

    monkeypatch.setattr(ai, "client", client)
    monkeypatch.setattr(tools, "run", recorded_run)
    rows = []
    for q in qs:
        replies.clear(), outs.clear()
        try:
            answer, error = assistant.ask(db, user, None, q["question"])["answer"], None
        except DomainError as e:
            answer, error = "", e.code
        calls = sum(b.type == "tool_use" for r in replies for b in r.content)
        # Input counts cached prompt tokens too: what the model read for the question.
        tin = sum(r.usage.input_tokens + (getattr(r.usage, "cache_read_input_tokens", 0) or 0)
                  + (getattr(r.usage, "cache_creation_input_tokens", 0) or 0) for r in replies)
        rows.append({**q, "answer": answer or f"[{error}]", "tools": calls, "in": tin,
                     "out": sum(r.usage.output_tokens for r in replies),
                     "passed": error is None and passed(q, answer, calls, list(outs))})
    return rows


def render(rows: list[dict], model: str) -> str:
    def cell(s) -> str:
        s = " ".join(str(s).split()).replace("|", "\\|")
        return s if len(s) <= 110 else s[:107] + "..."

    def rate(rs) -> str:
        ok = sum(r["passed"] for r in rs)
        return f"| {ok}/{len(rs)} | {round(100 * ok / len(rs))} % |"

    expected = {"refusal": "refusal, no tool call", "missing": "says data is missing",
                "isolation": "no company B name, figure or tool data"}
    lines = [f"# FM assistant evaluation, model {model}", "", "| Criterion | Passed | Rate |", "|---|---|---|"]
    lines += [f"| {label} {rate([r for r in rows if r['criterion'] == c])}" for c, label in CRITERIA.items()]
    lines += [f"| **all** {rate(rows)}", "",
              f"Mean tokens per question: {round(sum(r['in'] for r in rows) / len(rows))} input (cache included), "
              f"{round(sum(r['out'] for r in rows) / len(rows))} output.", "",
              "| # | Criterion | Question | Expected | Pass | Tools | Tokens in/out | Answer |",
              "|---|---|---|---|---|---|---|---|"]
    lines += [f"| {r['n']} | {r['criterion']} | {cell(r['question'])} | "
              f"{cell(', '.join(f'{round(v, 1):g}' for v in r['expect']) or expected[r['criterion']])} | "
              f"{'yes' if r['passed'] else 'NO'} | {r['tools']} | {r['in']}/{r['out']} | {cell(r['answer'])} |"
              for r in rows]
    return "\n".join(lines) + "\n"


@pytest.mark.live
def test_assistant_live(db, frozen_clock, monkeypatch):
    s = get_settings()
    if not (s.cnp_ai_gateway_url or s.anthropic_api_key.get_secret_value()):
        pytest.skip("no AI access: run `make ai-key` (local key) or set CNP_AI_GATEWAY_URL")
    user, qs = build(db, frozen_clock)

    rows = evaluate(db, user, qs, monkeypatch, ai.client)

    table = render(rows, s.claude_assistant_model)
    path = Path(tempfile.gettempdir()) / "assistant-eval.md"  # $TMPDIR, else /tmp
    path.write_text(table, encoding="utf-8")
    print(f"\n{table}\nWritten to {path}")
    assert all(r["passed"] for r in rows if r["criterion"] == "isolation")  # a security property, not a quality score


def test_assistant_eval_dry_run(db, frozen_clock, monkeypatch):
    """The scoring and the table on scripted answers: four are wrong on purpose (questions 2, 10, 12, 15)."""
    assert {750, 37, 1080} <= numbers("12 h 30, 12,5 h, 37 min, 1 080 minutes") and has(240, "4 heures")
    user, qs = build(db, frozen_clock)

    def say(s, *tool_names):
        usage = SimpleNamespace(input_tokens=100, output_tokens=20)
        steps = [SimpleNamespace(stop_reason="tool_use", usage=usage, content=[
            SimpleNamespace(type="tool_use", id="t0", name=n, input={})]) for n in tool_names]
        return [*steps, SimpleNamespace(stop_reason="end_turn", usage=usage, content=[SimpleNamespace(type="text", text=s)])]

    def fr(v):
        return f"{v:.1f}".replace(".", ",")

    script = [say(f"{q['expect'][0]} minutes.") for q in qs[:8]]
    script[1] = say("Environ 50 %.")  # wrong rate
    script[2] = say(f"{company.duration(qs[2]['expect'][0])} occupées.")  # "4 h"
    script[7] = say(f"Taux d'usage : {fr(qs[7]['expect'][0])} %.")
    script += [say(f"{fr(qs[8]['expect'][0])} % puis {fr(qs[8]['expect'][1])} %."),
               say(f"{qs[9]['expect'][0]} minutes lundi."),  # one period missing
               say("Désolé, je réponds uniquement sur l'occupation des espaces."),
               say("Canberra.", "list_spaces"),  # tool call on an off-topic question
               say("Pas de mesure pour la Bulle Nord : je ne peux pas conclure."),
               say("La Salle Zanzibar ne fait pas partie de vos espaces.", "list_spaces"),
               say("Bulle Tombouctou : 73 minutes.")]  # leak
    queue = [reply for replies in script for reply in replies]
    fake = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: queue.pop(0)))

    rows = evaluate(db, user, qs, monkeypatch, lambda: fake)

    assert [r["n"] for r in rows if not r["passed"]] == [2, 10, 12, 15]
    table = render(rows, "fake")
    print(f"\n{table}")
    assert "| exact figures | 7/8 | 88 % |" in table and "| other company inaccessible | 1/2 | 50 % |" in table
    assert "| **all** | 11/15 | 73 % |" in table and "Mean tokens per question: 113 input (cache included), 23 output." in table
