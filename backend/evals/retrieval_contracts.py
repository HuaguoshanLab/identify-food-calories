"""Reviewed retrieval labels and a catalog-derived plan, independent of model output."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import Field, model_validator

from app.nutrition.service import normalize_food_name
from evals.contracts import Case, ContractError, ROOT, StrictModel, digest, file_hash

DATASET = ROOT / "evals/retrieval-cases.json"


class RetrievalLabel(StrictModel):
    id: str
    query: str = Field(min_length=1, max_length=200)
    proposed_action: str
    proposed_relevant_food_ids: list[str]
    proposed_irrelevant_food_ids: list[str]
    rationale: str
    review: dict[str, Any]

    @model_validator(mode="after")
    def consistent(self):
        if self.proposed_action not in {"PASS", "ASK"} or set(
            self.proposed_relevant_food_ids
        ) & set(self.proposed_irrelevant_food_ids):
            raise ValueError("invalid approved retrieval expectation")
        if len(set(self.proposed_relevant_food_ids)) != len(
            self.proposed_relevant_food_ids
        ):
            raise ValueError("duplicate relevance labels")
        return self

    def scoring_case(self) -> Case:
        # Reuse the frozen action, exclusion and Top-3 scorer, without Fake fixtures.
        return Case(
            id=self.id,
            suite="search",
            scenario=f"{self.query} · {self.rationale}",
            user_input=self.query,
            execution={"search_case_id": self.id},
            expected={
                "action": self.proposed_action,
                "target_food_ids": self.proposed_relevant_food_ids,
                "excluded_food_ids": self.proposed_irrelevant_food_ids,
                "candidate_limit": 3,
            },
            criteria=[
                "相关目标必须进入前三项",
                "PASS/ASK 必须符合审核预期",
                "明确排除项不得进入结果",
                "候选最多三项，目录和索引必须绑定",
            ],
        )


def load_reviewed(path: Path = DATASET) -> dict[str, Any]:
    value = json.loads(path.read_bytes())
    if (
        value.get("schema_version") != "retrieval-label-review.v1"
        or value.get("evidence") != "independently_reviewed"
    ):
        raise ContractError("real retrieval requires independently reviewed labels")
    review = value.get("human_approval", {})
    if (
        not review.get("reviewer")
        or not review.get("label_source")
        or review.get("reviewed_cases_sha256") != digest(value["cases"])
    ):
        raise ContractError("retrieval review must bind the exact approved cases")
    catalog = ROOT / value["source_catalog"]["repository_path"]
    if (
        catalog.resolve().parent != (ROOT / "app/nutrition/data").resolve()
        or file_hash(catalog) != value["source_catalog"]["sha256"]
    ):
        raise ContractError("reviewed catalog bytes changed")
    foods = json.loads(catalog.read_bytes())["foods"]
    ids = {food["stable_id"] for food in foods}
    labels = [RetrievalLabel.model_validate(row) for row in value["cases"]]
    if len(ids) != value["source_catalog"]["food_count"] or len(
        {row.id for row in labels}
    ) != len(labels):
        raise ContractError("catalog or case identity coverage mismatch")
    for row in labels:
        if (
            not (
                set(row.proposed_relevant_food_ids)
                | set(row.proposed_irrelevant_food_ids)
            )
            <= ids
        ):
            raise ContractError("reviewed relevance ID is outside the bound catalog")
    return value


def catalog_plan(dataset: dict[str, Any]) -> dict[str, Any]:
    """Index every controlled name of every qualified reference food, never label targets."""
    catalog = json.loads(
        (ROOT / dataset["source_catalog"]["repository_path"]).read_bytes()
    )
    entries = []
    for food in catalog["foods"]:
        if not food["is_qualified"]:
            raise ContractError("reviewed catalog contains an ineligible food")
        names = sorted(
            {
                normalize_food_name(name)
                for name in [food["canonical_name"], *food["aliases"]]
            }
        )
        for name in names:
            entries.append({"stable_id": food["stable_id"], "name": name})
    return {
        "catalog_sha256": dataset["source_catalog"]["sha256"],
        "catalog_version": catalog["version"],
        "food_count": len(catalog["foods"]),
        "entries": entries,
        "name_count": len(entries),
        "manifest_sha256": digest(entries),
        "embedding_model": "text-embedding-v4",
        "embedding_dimension": 1024,
        "adapter_version": "dashscope-text-embedding-v4-1024.v1",
        "retrieval_version": "retrieval-06-3-v1",
        "scope": "isolated reference-catalog snapshot; not the application's active production index",
    }
