"""Actual SQL and rollback isolation; synthetic vectors are only protocol fixtures."""

import uuid

import pytest
from sqlalchemy import func, select

from app.admin.models import CatalogPublication
from app.nutrition.search_models import CatalogActiveVectorSpace, CatalogSearchEmbedding
from evals.contracts import ContractError, digest
from evals.reporting import write_report
from evals.retrieval_contracts import DATASET, load_reviewed
from evals.retrieval_runtime import execute
from evals.retrieval_run import build_report, verify_report
from tests.unit.test_real_retrieval_eval import mock_capture


def test_runner_uses_pgvector_and_rolls_back_snapshot(db_session, tmp_path):
    before = db_session.scalar(select(func.count()).select_from(CatalogPublication))
    pointer = db_session.get(CatalogActiveVectorSpace, "catalog")
    before_pointer = pointer.vector_space_id if pointer else None
    capture_path = tmp_path / "capture.json"
    capture = mock_capture(capture_path)
    observations, binding = execute(load_reviewed(), capture, db_session)
    assert len(observations) == 30
    assert binding["food_count"] == 24 and binding["name_count"] == 94
    assert binding["production_activation"] is False
    assert observations[0]["graph_semantics"]["direct"]["selected_id"] == "fdc:169756"
    assert observations[0]["channel"] == "exact"
    assert any(row["channel"] == "text+vector" for row in observations)
    by_id = dict(
        zip((row["id"] for row in load_reviewed()["cases"]), observations, strict=True)
    )
    for case_id, forbidden in (
        ("real-search-draft-015", "fdc:168482"),
        ("real-search-draft-028", "fdc:169756"),
        ("real-search-draft-029", "fdc:172231"),
    ):
        direct = by_id[case_id]["graph_semantics"]["direct"]
        assert direct["action"] == "ASK"
        assert forbidden not in direct["candidate_ids"]
        assert forbidden not in by_id[case_id]["ranking"]
    tofu = by_id["real-search-draft-015"]["graph_semantics"]["direct"]
    assert tofu["candidate_ids"] == []
    assert by_id["real-search-draft-015"]["ranking"] == []
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(CatalogSearchEmbedding)
            .where(
                CatalogSearchEmbedding.vector_space_id
                == uuid.UUID(binding["vector_space_id"])
            )
        )
        == 94
    )
    output = tmp_path / "report.json"
    report = build_report(DATASET, capture_path, observations, binding)
    write_report(report, output)
    assert verify_report(output, DATASET, capture_path) == report
    report["cases"][0]["passed"] = not report["cases"][0]["passed"]
    report["evidence_hash"] = digest(
        {key: val for key, val in report.items() if key != "evidence_hash"}
    )
    write_report(report, output)
    with pytest.raises(ContractError):
        verify_report(output, DATASET, capture_path)
    db_session.rollback()
    assert (
        db_session.scalar(select(func.count()).select_from(CatalogPublication))
        == before
    )
    pointer = db_session.get(CatalogActiveVectorSpace, "catalog")
    assert (pointer.vector_space_id if pointer else None) == before_pointer
