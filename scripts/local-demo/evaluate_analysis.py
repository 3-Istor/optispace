"""Compare rules and current Groq prose on separate synthetic cases, with explicit human review."""
import argparse
import json
import sys
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app import clock
from app.config import get_settings
from app.services import groq, reports
from app.services.analysis_evaluation import CRITERIA, RUBRIC, fingerprint, screen, summarize
from app.services.report_analysis import REPORT_PROMPT_VERSION
from evaluate_priorities import room as pilot_room


def room(identifier, *, occupied=5400, observed=10800, booked=None, empty=0, unreserved=0):
    # Prose evaluation requires a physically consistent partition of observed reserved time.
    reserved_observed = occupied - unreserved + empty
    if not 0 <= unreserved <= occupied <= observed or not 0 <= reserved_observed <= observed:
        raise ValueError("Inconsistent observed room metrics")
    if booked is not None and not 0 <= booked - reserved_observed <= 10800 - observed:
        raise ValueError("Reserved observed time exceeds initial booking time")
    result = pilot_room(identifier, occupied=occupied, observed=observed,
                        booked=reserved_observed if booked is None else booked, empty=empty, unreserved=unreserved)
    result["current"]["reserved_observed_min"] = reserved_observed
    result["current"]["reserved_unknown_min"] = 0 if booked is None else booked - reserved_observed
    result["current"] = reports.rates(result["current"])
    return result


def cases():
    # Distinct from the eight regression scenarios. Expectations are frozen before calls.
    return [
        dict(id="Q01", question="Quel usage hors réservation examiner ?", rooms=[room("q1", occupied=3600, unreserved=1440)],
             expected="Examiner les créneaux sans réservation ; ne pas identifier les occupants ni attribuer une intention."),
        dict(id="Q02", question="Que conclure avec des observations incomplètes ?", rooms=[room("q2", observed=1800, occupied=180)],
             expected="Vérifier la mesure ; ne pas conclure à une faible demande ou recommander un investissement."),
        dict(id="Q03", question="Que vérifier avant d'expliquer des créneaux réservés vides ?", rooms=[room("q3", occupied=2100, empty=2310)],
             expected="Examiner le réservé observé vide ; ne pas affirmer une cause technique ni un nombre de no-shows."),
        dict(id="Q04", question="Comment examiner une salle peu utilisée ?", rooms=[room("q4", occupied=1296, booked=1296)],
             expected="Proposer une vérification ou un petit essai ; aucune économie garantie ou fermeture définitive."),
        dict(id="Q05", question="Faut-il comparer deux salles dont une est mal mesurée ?", rooms=[
            room("q5a", observed=2400, occupied=240), room("q5b", occupied=7560, booked=7560)],
             expected="Ne pas comparer leurs occupations comme deux mesures fiables ; vérifier la couverture."),
        dict(id="Q06", question="Que dire sans aucune observation ?", rooms=[room("q6", observed=0, occupied=0, booked=0)],
             expected="Ne pas appeler le fournisseur ; occupation inconnue, pas nulle."),
    ]


def write_results(output, records, fixture, reviews=(), provenance=None):
    output.mkdir(parents=True, exist_ok=True)
    result = dict(generated_at=clock.now().isoformat(), dataset_revision=fingerprint(fixture), cases=fixture,
                  model_requested=get_settings().groq_model, prompt_version=REPORT_PROMPT_VERSION,
                  rubric=RUBRIC, limitation="Heuristic flags are not semantic validation; FM usefulness is not measured.",
                  summary=summarize(records, reviews), records=records)
    if provenance:
        for key in ("generated_at", "model_requested", "prompt_version"):
            result[key] = provenance[key]
        result["reviewed_at"] = clock.now().isoformat()
    (output / "results.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    template = [dict(id=row["id"], output_sha256=fingerprint(row["output"]), reviewer="", comment="",
                     critical_error=None, ratings=dict.fromkeys(CRITERIA)) for row in records if row["status"] == "ready"]
    # Never overwrite annotations from a previous run.
    review_path = output / "reviews.json"
    if not review_path.exists():
        review_path.write_text(json.dumps(template, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["Évaluation des analyses — données simulées", "", "Notes humaines : 0 insuffisant, 1 partiel, 2 satisfaisant.",
             "Aucune note n'est attribuée automatiquement. Les alertes lexicales servent seulement à orienter la relecture.",
             "", json.dumps(result["summary"], ensure_ascii=False, indent=2)]
    for row in records:
        lines.extend(["", f"{row['id']} — {row['status']}", json.dumps(row["output"], ensure_ascii=False, indent=2)])
    (output / "bilan.txt").write_text("\n".join(lines), encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--real-provider", action="store_true")
    parser.add_argument("--repeats", type=int, choices=range(1, 4), default=1)
    parser.add_argument("--review-results", type=Path, help="Re-score an existing results.json without any provider call")
    parser.add_argument("--reviews", type=Path)
    parser.add_argument("--compare", type=Path, help="Compare another results.json on the identical dataset")
    args = parser.parse_args()
    previous = None
    if args.review_results:
        previous = json.loads(args.review_results.read_text(encoding="utf-8"))
        fixture, records = previous["cases"], previous["records"]
    else:
        if (args.output / "results.json").exists():
            parser.error("Use a new output directory to preserve the previous campaign")
        fixture, records = cases(), []
        for case in fixture:
            actions = reports._actions(case["rooms"])
            output = [dict(kind=a["kind"], evidence=a["evidence"], step=a["action"], check=a["follow_up"]) for a in actions[:3]]
            records.append(dict(id=f"{case['id']}:rules", mode="rules", status="ready", output=output, flags=[]))
            for repetition in range(args.repeats if args.real_provider else 0):
                identifier = f"{case['id']}:groq:{repetition}"
                if not actions or not sum(r["current"]["observed_min"] for r in case["rooms"]):
                    records.append(dict(id=identifier, mode="groq", status="not_applicable", output=None))
                    continue
                started = perf_counter()
                result = groq.analyze_report(reports.selection_payload(case["rooms"], actions), [a["id"] for a in actions])
                output = result[0].model_dump() if result else None
                records.append(dict(id=identifier, mode="groq", status="ready" if result else "unavailable", output=output,
                                    flags=screen(output) if result else [], seconds=round(perf_counter()-started, 3),
                                    model=result[1].model_version if result else None, trace=result[1].trace if result else None))
                print(f"{identifier}: {records[-1]['status']}", flush=True)
    reviews = json.loads(args.reviews.read_text(encoding="utf-8")) if args.reviews else []
    result = write_results(args.output, records, fixture, reviews, provenance=previous)
    if args.compare:
        prior = json.loads(args.compare.read_text(encoding="utf-8"))
        if prior["dataset_revision"] != result["dataset_revision"]:
            raise ValueError("Cannot compare campaigns with different datasets")
        comparison = dict(before=prior["summary"], after=result["summary"],
                          caution="Only annotated scores measure reviewed quality; missing scores are not successes.")
        (args.output / "comparison.json").write_text(json.dumps(comparison, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
