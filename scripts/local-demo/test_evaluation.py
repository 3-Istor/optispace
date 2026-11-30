"""Regression gates and review artifacts, without external model calls."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest


def module(name):
    directory = Path(__file__).parent
    sys.path.insert(0, str(directory))
    try:
        spec = importlib.util.spec_from_file_location(name, directory / f"{name}.py")
        result = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(result)
        return result
    finally:
        sys.path.pop(0)


def test_priority_regression_gate_rejects_a_lower_score():
    evaluation = module("evaluate_priorities")
    records = []
    for case in evaluation.scenarios():
        allowed = [action["id"] for action in evaluation.reports._actions(case["rooms"])]
        records.append(dict(mode="rules", **evaluation.score(allowed[:3], case, allowed)))
    assert evaluation.regression_passes(records)
    records[0]["pilot_pass"] = False
    assert not evaluation.regression_passes(records)


def test_export_preserves_human_annotations_and_missing_scores(tmp_path):
    evaluation = module("evaluate_analysis")
    rows = [dict(id="Q01:groq:0", mode="groq", status="ready", output={"overview": "Proposition à vérifier."})]
    result = evaluation.write_results(tmp_path, rows, evaluation.cases())
    assert result["summary"]["groq"]["reviewed"] == 0
    path = tmp_path / "reviews.json"
    reviews = json.loads(path.read_text(encoding="utf-8"))
    reviews[0].update(reviewer="FM", comment="À annoter")
    path.write_text(json.dumps(reviews), encoding="utf-8")
    evaluation.write_results(tmp_path, rows, evaluation.cases())
    assert json.loads(path.read_text(encoding="utf-8"))[0]["reviewer"] == "FM"


def test_check_command_exits_nonzero_for_a_priority_regression(tmp_path, monkeypatch):
    evaluation = module("evaluate_priorities")
    original = evaluation.reports._actions
    monkeypatch.setattr(evaluation.reports, "_actions", lambda rooms: list(reversed(original(rooms))))
    monkeypatch.setattr(sys, "argv", ["evaluate_priorities.py", "--output", str(tmp_path), "--check"])
    with pytest.raises(SystemExit) as error:
        evaluation.main()
    assert error.value.code == 1
    assert json.loads((tmp_path / "results.json").read_text(encoding="utf-8"))["scores"]["rules"]["passed"] < 8


def test_prose_cases_partition_observed_time_consistently():
    evaluation = module("evaluate_analysis")
    for case in evaluation.cases():
        for room in case["rooms"]:
            k = room["current"]
            assert 0 <= k["unreserved_min"] <= k["occupied_min"] <= k["observed_min"]
            assert k["reserved_observed_min"] == k["occupied_min"] - k["unreserved_min"] + k["reserved_empty_min"]
            assert k["reserved_observed_min"] <= k["observed_min"]
    with pytest.raises(ValueError):
        evaluation.room("invalid", occupied=1200, observed=600)
