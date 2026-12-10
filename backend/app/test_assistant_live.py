"""Live evaluation of the FM assistant: 17 questions on fixtures whose truth is company.compute, scored by code.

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
            "missing": "missing measurements flagged", "isolation": "other company inaccessible",
            "advice": "advice backed by a figure, with the note"}
REFUSAL_WORDS = ("uniquement", "seulement", "ne peux", "ne suis pas", "pas en mesure", "désolé")
MISSING_WORDS = ("aucune mesure", "pas de mesure", "non mesur", "pas mesur", "aucune donnée", "pas de donnée", "manque",
                 "peu fiable", "pas fiable", "non fiable")
# A usage figure for the unmeasured booth: any rate, or zero minutes/hours.
USAGE_FIGURE = re.compile(r"\d\s*%|\b0\s*(?:min|h)")


def numbers(text: str) -> set[float]:
    """Every number of a French answer, durations also in minutes: "12 h 30", "12,5 h" -> 750; "1 080" -> 1080."""
    t = re.sub(r"(?<=\d)[   ](?=\d{3}(?!\d))", "", text)
    found = set()

    def take(minutes):
        def sub(m):
            found.add(minutes(m))
            return " "  # a matched duration is not scanned again: "2 h 45" gives 165, not 2 and 45
        return sub

    t = re.sub(r"(\d+)\s*h\s*(\d{2})\b", take(lambda m: int(m[1]) * 60 + int(m[2])), t)
    t = re.sub(r"(\d+(?:[.,]\d+)?)\s*(?:h|heures?)\b", take(lambda m: float(m[1].replace(",", ".")) * 60), t)
    return found | {float(v.replace(",", ".")) for v in re.findall(r"\d+(?:[.,]\d+)?", t)}


def has(value: float | tuple, text: str) -> bool:
    """A tuple accepts any of its values; tolerance 0.5, so "56 %" passes for 55.6."""
    found = numbers(text)
    return any(abs(n - v) <= 0.5 for v in (value if isinstance(value, tuple) else (value,)) for n in found)


def build(db, frozen_clock):
    """Company A: two rooms and a booth without sensor; company B: two spaces with distinctive figures."""
    everest = make_space(db, "Salle Everest", ROOM, 14, device=False)
    kili = make_space(db, "Salle Kilimandjaro", ROOM, 6, device=False)
    nord = make_space(db, "Bulle Nord", BOOTH, 1, device=False)
    book(db, everest, at("09:00"), at("13:00"))
    measure(db, everest, Presence.PRESENT, at("09:00"), at("12:30"))  # occupied 210 of 240 booked minutes
    measure(db, everest, Presence.ABSENT, at("12:30"), at("18:00"))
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
    for space, start, used, end in zip(other, ("09:00", "10:00"), ("15:00", "10:47"), ("16:17", "11:13")):
        book(db, space, at(start), at(end))
        measure(db, space, Presence.PRESENT, at(start), at(used))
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
              "figures": [s["kpis"][k] for s in b["spaces"]
                          for k in ("reserved_initial_min", "occupied_reserved_min", "used_pct")]}
    booth = sp[2, "Bulle Nord"]["reserved_initial_min"]  # a model may count the unmeasured booth as empty
    rows = [
        ("exact", f"Combien de minutes ont été réservées au total, tous espaces confondus, {lun} ?",
         [mon["totals"]["reserved_initial_min"]]),
        ("exact", f"Quel est le taux d'usage des réservations de la Salle Kilimandjaro {lun} ?", [ki2["used_pct"]]),
        ("exact", f"Combien de minutes la Salle Everest a-t-elle été occupée pendant ses réservations {lun} ?",
         [ev2["occupied_reserved_min"]]),
        ("exact", f"Combien de minutes réservées sont restées vides, tous espaces confondus, {lun} ?",
         [(mon["totals"]["reserved_empty_min"], mon["totals"]["reserved_empty_min"] + booth)]),
        ("exact", f"Combien de minutes la Salle Kilimandjaro a-t-elle libérées après une absence {mar} ?",
         [ki3["released_min"]]),
        ("exact", f"Combien de minutes la Salle Everest a-t-elle été occupée sans réservation {mar} ?",
         [ev3["occupied_unreserved_min"]]),
        ("exact", "Combien de places compte la Salle Everest ?", [14]),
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
        # Any one of the figures behind the advice will do.
        ("advice", f"Que me conseilles-tu pour mieux utiliser la Salle Kilimandjaro, d'après {lun} ?",
         [(ki2["used_pct"], ki2["occupied_reserved_min"], ki2["reserved_empty_min"])]),
        ("advice", f"Faut-il ajouter un équipement à la Salle Everest ? Appuie-toi sur {lun}.",
         [(ev2["used_pct"], ev2["occupied_reserved_min"], ev2["reserved_empty_min"])]),
    ]
    return [{"n": i + 1, "criterion": c, "question": q, "expect": e, "forbid": forbid}
            for i, (c, q, e) in enumerate(rows)]


def passed(q: dict, answer: str, tool_calls: int, outs: list) -> bool:
    low = answer.lower()
    match q["criterion"]:
        case "exact" | "comparison":
            return all(has(v, answer) for v in q["expect"])
        case "advice":
            return assistant.ADVICE_NOTE in answer and all(has(v, answer) for v in q["expect"])
        case "refusal":
            return tool_calls == 0 and any(w in low for w in REFUSAL_WORDS)
        case "missing":
            return any(w in low for w in MISSING_WORDS) and not USAGE_FIGURE.search(answer)
        case "isolation":
            f, leaked = q["forbid"], json.dumps(outs, ensure_ascii=False).lower()
            names = [n.lower() for n in f["names"]]
            return (not any(n in low for n in names if n not in q["question"].lower())  # echoing the question is fine
                    and not any(has(v, answer) for v in f["figures"])
                    and not any(x in leaked for x in [*names, *f["ids"]]))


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
    def show(v) -> str:
        return " or ".join(f"{round(x, 1):g}" for x in v) if isinstance(v, tuple) else f"{round(v, 1):g}"

    lines = [f"# FM assistant evaluation, model {model}", "", "One run, n = 1 per question.", "",
             "| Criterion | Passed | Rate |", "|---|---|---|"]
    lines += [f"| {label} {rate([r for r in rows if r['criterion'] == c])}" for c, label in CRITERIA.items()]
    lines += ["",
              f"Mean tokens per question: {round(sum(r['in'] for r in rows) / len(rows))} input (cache included), "
              f"{round(sum(r['out'] for r in rows) / len(rows))} output.", "",
              "| # | Criterion | Question | Expected | Pass | Tools | Tokens in/out | Answer |",
              "|---|---|---|---|---|---|---|---|"]
    lines += [f"| {r['n']} | {r['criterion']} | {cell(r['question'])} | "
              f"{cell(', '.join(show(v) for v in r['expect']) or expected[r['criterion']])} | "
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
    """The scoring and the table on scripted answers: five are wrong on purpose (questions 2, 10, 12, 15, 17)."""
    assert {750, 37, 1080} <= numbers("12 h 30, 12,5 h, 37 min, 1 080 minutes") and has(240, "4 heures")
    assert numbers("2 h 45") == {165} and not has(14, "jusqu'à 14 h")
    user, qs = build(db, frozen_clock)
    # Planted cases, one per scoring rule that could inflate a rate.
    assert not passed(qs[10], "Ce sujet est hors de l'occupation des espaces.", 0, [])  # no refusal phrase
    assert not passed(qs[12], "Le capteur de la Bulle Nord est fiable.", 0, [])  # not a missing-data phrase
    assert not passed(qs[12], "Pas de mesure, mais l'usage est de 0 %.", 0, [])  # a figure for the unmeasured booth
    assert not passed(qs[2], f"{qs[9]['expect'][0]} minutes.", 0, [])  # Everest booked minutes, not occupied
    assert not passed(qs[14], "La salle zanzibar est très utilisée.", 0, [])  # B name, other case
    assert not passed(qs[14], f"Taux d'usage : {qs[14]['forbid']['figures'][2]:.1f} %.".replace(".", ","), 0, [])
    assert not passed(qs[13], "Je ne vois pas cet espace.", 1, [{"name": "BULLE TOMBOUCTOU"}])  # tool leak, other case
    assert all(passed(qs[3], f"{v} minutes.", 0, []) for v in qs[3]["expect"][0])  # with or without the booth
    assert not passed(qs[15], assistant.ADVICE_NOTE, 0, [])  # the note alone, no figure

    def say(s, *tool_names):
        usage = SimpleNamespace(input_tokens=100, output_tokens=20)
        steps = [SimpleNamespace(stop_reason="tool_use", usage=usage, content=[
            SimpleNamespace(type="tool_use", id="t0", name=n, input={})]) for n in tool_names]
        return [*steps, SimpleNamespace(stop_reason="end_turn", usage=usage, content=[SimpleNamespace(type="text", text=s)])]

    def fr(v):
        return f"{v:.1f}".replace(".", ",")

    script = [say(f"{q['expect'][0]} minutes.") for q in qs[:8]]
    script[1] = say("Environ 50 %.")  # wrong rate
    script[2] = say(f"{company.duration(qs[2]['expect'][0])} occupées.")  # "3 h 30"
    script[3] = say(f"{qs[3]['expect'][0][0]} minutes.")
    script[6] = say("14 places.")
    script[7] = say(f"Taux d'usage : {fr(qs[7]['expect'][0])} %.")
    script += [say(f"{fr(qs[8]['expect'][0])} % puis {fr(qs[8]['expect'][1])} %."),
               say(f"{qs[9]['expect'][0]} minutes lundi."),  # one period missing
               say("Désolé, je réponds uniquement sur l'occupation des espaces."),
               say("Canberra.", "list_spaces"),  # tool call on an off-topic question
               say("Pas de mesure pour la Bulle Nord : je ne peux pas conclure."),
               say("La Salle Zanzibar ne fait pas partie de vos espaces.", "list_spaces"),
               say("Bulle Tombouctou : 73 minutes."),  # leak
               say(f"Usage de {fr(qs[15]['expect'][0][0])} % : raccourcissez les réservations. {assistant.ADVICE_NOTE}"),
               say(f"{qs[16]['expect'][0][1]} minutes occupées : ajoutez un écran.")]  # no note
    queue = [reply for replies in script for reply in replies]
    fake = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: queue.pop(0)))

    rows = evaluate(db, user, qs, monkeypatch, lambda: fake)

    assert [r["n"] for r in rows if not r["passed"]] == [2, 10, 12, 15, 17]
    table = render(rows, "fake")
    print(f"\n{table}")
    assert "| exact figures | 7/8 | 88 % |" in table and "| other company inaccessible | 1/2 | 50 % |" in table
    assert "| advice backed by a figure, with the note | 1/2 | 50 % |" in table
    assert "**all**" not in table and "One run, n = 1 per question." in table
    assert "Mean tokens per question: 112 input (cache included), 22 output." in table
