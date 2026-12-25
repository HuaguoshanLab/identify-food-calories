"""One case/report protocol. Labels never enter the provider or execution path."""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ROOT = Path(__file__).resolve().parents[1]
ARCHIVED_DATASET = ROOT / "evals/cases.json"
DEFAULT_DATASET = ROOT / "evals/serving-cases.json"
MODEL_DATASET = ROOT / "evals/model-cases.json"


class ContractError(ValueError):
    pass


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FoodLabel(StrictModel):
    stable_id: str = Field(min_length=1)
    grams: Decimal = Field(gt=0, le=2000, allow_inf_nan=False)


class MealExpected(StrictModel):
    status: Literal["completed", "waiting_input", "failed", "limit_reached"]
    foods: list[FoodLabel]
    question_fields: list[Literal["grams", "food", "preparation", "edible_portion"]]
    unaccounted_names: list[str]
    provider_calls: int = Field(ge=0, le=4)
    report_required: bool
    totals: dict[str, Decimal] | None
    estimated: bool | None = None

    @model_validator(mode="after")
    def consistent(self) -> MealExpected:
        if self.status == "waiting_input" and not self.question_fields:
            raise ValueError("waiting input requires a question")
        if self.status == "completed" and self.question_fields:
            raise ValueError("completed cannot have questions")
        if self.report_required != (self.totals is not None):
            raise ValueError("report and totals expectations disagree")
        if self.totals is not None and (
            set(self.totals) != set(NUTRIENTS)
            or any(not x.is_finite() or x < 0 for x in self.totals.values())
        ):
            raise ValueError("invalid reference totals")
        return self


NUTRIENTS = ("energy_kcal", "protein_g", "fat_g", "carbohydrate_g")


class Case(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]+$")
    suite: Literal["meal", "vision", "search"]
    scenario: str = Field(min_length=1)
    user_input: str = Field(min_length=1)
    execution: dict[str, Any]
    expected: dict[str, Any]
    criteria: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def valid_execution(self) -> Case:
        if self.suite in {"meal", "vision"}:
            MealExpected.model_validate(self.expected)
        if self.suite == "meal":
            if (
                set(self.execution) != {"semantic_tags", "input"}
                or len(self.execution["semantic_tags"]) != 1
            ):
                raise ValueError("invalid meal execution")
            args = self.execution["input"]
            if set(args) - {"message", "history", "resume_payload", "provider_fixture"}:
                raise ValueError("unexpected execution input")
            if not isinstance(args.get("history"), list) or len(args["history"]) > 1:
                raise ValueError("history must contain at most one setup input")
            if args.get("message") != self.user_input:
                raise ValueError("user input and executed input disagree")
            fixture = args.get("provider_fixture")
            if fixture is not None:
                from app.providers.reasoning.dto import ParsedMealDTO

                ParsedMealDTO.model_validate(fixture)
        elif self.suite == "vision":
            from app.providers.vision.dto import VisionMealItemDTO

            if set(self.execution) != {"items", "fault"} or self.execution[
                "fault"
            ] not in {None, "transient", "permanent", "timeout", "outcome_unknown"}:
                raise ValueError("invalid vision execution")
            for item in self.execution["items"]:
                VisionMealItemDTO.model_validate(item)
        elif set(self.execution) != {"search_case_id"}:
            raise ValueError("invalid search execution")
        return self


class LabelReview(StrictModel):
    reviewer: str = Field(min_length=1)
    label_source: str = Field(min_length=1)
    reviewed_cases_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class Dataset(StrictModel):
    schema_version: Literal["agent-cases.v3"]
    dataset_version: str
    evidence: Literal["synthetic", "independent_draft", "independently_reviewed"]
    cases: list[Case] = Field(min_length=1)
    review: LabelReview | None = None

    @model_validator(mode="after")
    def unique(self) -> Dataset:
        if len({c.id for c in self.cases}) != len(self.cases):
            raise ValueError("duplicate case IDs")
        if self.evidence == "independently_reviewed":
            if self.review is None or self.review.reviewed_cases_sha256 != digest(
                [c.model_dump(mode="json") for c in self.cases]
            ):
                raise ValueError("independent review must bind the exact cases")
        elif self.review is not None:
            raise ValueError("draft or synthetic data cannot claim review")
        return self


def canonical(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()


def digest(value: object) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_dataset(path: Path) -> Dataset:
    data = Dataset.model_validate_json(path.read_bytes())
    if data.evidence == "synthetic" and any(
        c.suite == "meal" and "provider_fixture" not in c.execution["input"]
        for c in data.cases
    ):
        raise ContractError(
            "synthetic meal cases require explicit provider observations"
        )
    if data.evidence != "synthetic":
        if any(
            c.suite != "meal"
            or "provider_fixture" in c.execution["input"]
            or c.execution["semantic_tags"] != ["normal"]
            or c.execution["input"]["history"]
            or c.execution["input"]["resume_payload"] is not None
            for c in data.cases
        ):
            raise ContractError("model dataset must use unscripted text inputs")
    search = [c for c in data.cases if c.suite == "search"]
    if search:
        from evals.food_search.evaluate import validate_dataset

        fixtures = {
            c["case_id"]: c
            for c in validate_dataset(ROOT / "evals/food_search/cases.jsonl")
        }
        for c in search:
            fixture = fixtures.get(c.execution["search_case_id"])
            if (
                fixture is None
                or c.id != fixture["case_id"]
                or c.user_input != fixture["query"]
                or c.expected != fixture["expected"]
            ):
                raise ContractError(
                    "search labels drifted from activation safety contract"
                )
    return data


def source_hashes() -> dict[str, str]:
    # Bind prompts, provider factories, tools, catalog, graph, services and evaluator.
    paths = [
        *ROOT.glob("app/**/*.py"),
        *ROOT.glob("app/**/*.json"),
        *ROOT.glob("evals/*.py"),
        *ROOT.glob("evals/food_search/*.py"),
        ROOT / "pyproject.toml",
        ROOT / "uv.lock",
        ROOT / "evals/food_search/cases.jsonl",
        ROOT / "scripts/run_initialized_app.py",
    ]
    return {str(p.relative_to(ROOT)): file_hash(p) for p in sorted(paths)}
