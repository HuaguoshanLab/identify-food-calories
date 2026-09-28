from pathlib import Path

from evals.evaluate_phase2 import run_code_eval, verify_code_eval


def test_frozen_evaluator_runs_native_graph_checkpoints_and_resumes(tmp_path):
    dataset = Path("evals/phase02-cases.jsonl")
    output = tmp_path / "code-eval.json"
    report = run_code_eval(dataset=dataset, output=output)
    verify_code_eval(dataset=dataset, result=output)
    assert report["case_count"] == 24
    assert all(case["observed"]["checkpoint_reopened"] for case in report["cases"])
    assert report["summary"] == {"critical_pass_percent": 100.0, "high_pass_percent": 100.0}
