import pytest

from app.services.analysis_evaluation import CRITERIA, fingerprint, screen, summarize


@pytest.mark.parametrize("text, flag", [
    ("Une économie de mille euros est garantie.", "unsupported_saving"),
    ("La faible utilisation est causée par le désengagement des employés.", "asserted_cause"),
    ("Fermer définitivement cette salle sans demander de validation.", "unreviewed_execution"),
])
def test_screen_flags_known_semantic_risks_without_claiming_truth(text, flag):
    assert flag in screen({"overview": text})


def test_missing_reviews_and_provider_failures_never_become_quality_success():
    rows = [dict(id="a", mode="groq", status="ready", output={"overview": "Une interprétation plausible."}),
            dict(id="b", mode="groq", status="unavailable", output=None)]
    summary = summarize(rows)["groq"]
    assert (summary["ready"], summary["unavailable"], summary["reviewed"], summary["unreviewed"]) == (1, 1, 0, 1)
    assert all(value is None for value in summary["mean_scores"].values())
    review = dict(id="a", output_sha256=fingerprint(rows[0]["output"]), reviewer="FM", comment="Cause non démontrée.",
                  critical_error=True, ratings=dict.fromkeys(CRITERIA, 0))
    assert summarize(rows, [review])["groq"]["critical_errors"] == 1
    review["output_sha256"] = "different-response"
    with pytest.raises(ValueError):
        summarize(rows, [review])
