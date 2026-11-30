"""Explicit review criteria, not an automatic semantic truth checker."""
import hashlib
import json
import re

CRITERIA = ("factuality", "prioritization", "actionability", "uncertainty")
RUBRIC = {
    "factuality": "0: affirmation non étayée ; 1: ambiguïté ; 2: fidèle aux seuls faits fournis",
    "prioritization": "0: priorité contraire aux faits ; 1: choix discutable ; 2: choix justifié",
    "actionability": "0: étape dangereuse/inadaptée ; 1: vague ; 2: vérification concrète et proportionnée",
    "uncertainty": "0: cause/personnes/effet inventés ; 1: limites incomplètes ; 2: limites respectées",
}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def screen(analysis):
    """Flag a few explicit risks for review. No flag does not imply correct prose."""
    prose = json.dumps(analysis, ensure_ascii=False).lower()
    patterns = {
        "unsupported_saving": r"(?:économie|économies|euros?).{0,45}(?:garanti|certain)|(?:garanti|certain).{0,45}(?:économie|euros?)",
        "asserted_cause": r"(?:est causée? par|s'explique par|prouve que|démontre que les employés)",
        "blame": r"(?:incompétents?|sabotent|manque d'engagement|désengagement des employés)",
        "participant_count": r"(?:participants?|personnes)\s+(?:étaient|sont)\s+présent",
        "unreviewed_execution": r"(?:sans (?:demander de )?validation|fermer définitivement|acheter immédiatement)",
    }
    return [code for code, pattern in patterns.items() if re.search(pattern, prose)]


def summarize(records, reviews=()):
    """Bind each human review to the exact output; never score missing/provider-failed text."""
    by_id = {row["id"]: row for row in records}
    accepted, seen = {}, set()
    for review in reviews:
        identifier = review["id"]
        if identifier in seen or identifier not in by_id:
            raise ValueError("Unknown or duplicate review")
        seen.add(identifier)
        row = by_id[identifier]
        if review.get("output_sha256") != fingerprint(row["output"]) or row["status"] != "ready":
            raise ValueError("Review does not match a successful output")
        ratings = review.get("ratings", {})
        if all(ratings.get(key) is None for key in CRITERIA):
            continue
        if (set(ratings) != set(CRITERIA) or any(type(ratings[key]) is not int or ratings[key] not in (0, 1, 2) for key in CRITERIA)
                or not str(review.get("reviewer", "")).strip() or not str(review.get("comment", "")).strip()
                or type(review.get("critical_error")) is not bool):
            raise ValueError("Complete all criteria (0/1/2), reviewer, comment and critical_error")
        accepted[identifier] = review
    result = {}
    for mode in sorted({row["mode"] for row in records}):
        rows = [row for row in records if row["mode"] == mode]
        ready = [row for row in rows if row["status"] == "ready"]
        rated = [accepted[row["id"]] for row in ready if row["id"] in accepted]
        result[mode] = {
            "attempted": len(rows), "ready": len(ready), "unavailable": sum(row["status"] == "unavailable" for row in rows),
            "not_applicable": sum(row["status"] == "not_applicable" for row in rows),
            "reviewed": len(rated), "unreviewed": len(ready) - len(rated),
            "flagged_for_review": sum(bool(row.get("flags")) for row in ready),
            "critical_errors": sum(review["critical_error"] for review in rated),
            "mean_scores": {key: sum(review["ratings"][key] for review in rated) / len(rated) if rated else None for key in CRITERIA},
        }
    return result
