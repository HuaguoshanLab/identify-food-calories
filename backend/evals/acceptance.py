"""Release acceptance uses evaluator evidence; draft labels always block it."""

from pathlib import Path
from typing import Any

from evals.contracts import load_dataset
from evals.reporting import verify_report


def acceptance(
    *, regression: Path, model: Path, model_dataset: Path, dataset: Path, scope: str
) -> dict[str, Any]:
    fake = verify_report(regression, dataset)
    real = verify_report(model, model_dataset)
    labels = load_dataset(model_dataset)
    blockers = []
    if fake["mode"] != "fake" or fake["decision"] != "PASS":
        blockers.append("regression_not_passed")
    if {r["suite"] for r in fake["cases"]} != {"meal", "search", "vision"}:
        blockers.append("regression_coverage_incomplete")
    if real["mode"] != "model-replay" or real["decision"] != "PASS":
        blockers.append("real_text_model_not_passed")
    if labels.evidence != "independently_reviewed":
        blockers.append("independent_label_review_required")
    if scope == "full-agent":
        # The current repository contains no independently labelled image/semantic corpus.
        blockers.extend(
            ["real_image_acceptance_missing", "real_embedding_acceptance_missing"]
        )
    return {
        "scope": scope,
        "decision": "BLOCKED" if blockers else "PASS",
        "blockers": blockers,
        "regression_hash": fake["evidence_hash"],
        "model_hash": real["evidence_hash"],
    }
