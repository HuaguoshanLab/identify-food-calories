"""Explicit paid capture outside test mode; vectors remain in a private local file."""

from __future__ import annotations

import json
import os
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

from app.core.config import Settings
from app.core.embedding_budget import PostgresEmbeddingBudgetLedger
from app.providers.embedding.dashscope import DashScopeEmbeddingProvider
from app.providers.embedding.dto import EmbeddingRequest, EmbeddingResult
from app.providers.embedding.factory import create_embedding_provider
from app.providers.reasoning.dto import ProviderCallError
from evals.contracts import ContractError, digest, file_hash, source_hashes
from evals.retrieval_contracts import catalog_plan, load_reviewed


class EmbeddingCaptureTransport(httpx.AsyncBaseTransport):
    """Reserve the full single-call allowance before each HTTP attempt, including retries."""

    def __init__(self, *, max_cost: Decimal, per_attempt: Decimal, delegate=None):
        if (
            not max_cost.is_finite()
            or not per_attempt.is_finite()
            or not 0 < per_attempt <= max_cost
        ):
            raise ContractError("invalid real embedding capture budget")
        self.max_cost = max_cost
        self.per_attempt = per_attempt
        self.reserved = Decimal(0)
        self.requests = 0
        self.delegate = delegate or httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request):
        document = json.loads(await request.aread())
        names = document["input"]["texts"]
        if document.get("model") != "text-embedding-v4" or not 1 <= len(names) <= 10:
            raise ContractError("capture transport received unexpected embedding input")
        worst_case_cost = (
            Decimal(sum(len(name.encode("utf-8")) for name in names) + 4096)
            * Decimal("0.5")
            / 1_000_000
        )
        if worst_case_cost > self.per_attempt:
            raise ContractError(
                "embedding request exceeds conservative per-attempt allowance"
            )
        # The production request DTO bounds text to 200 characters per name.
        # One whole request allowance exceeds its worst-case token exposure at the pinned price.
        if self.reserved + self.per_attempt > self.max_cost:
            from app.providers.reasoning.dto import ProviderFailureKind

            raise ProviderCallError(
                kind=ProviderFailureKind.PERMANENT, code="EVAL_EMBEDDING_BUDGET"
            )
        self.reserved += self.per_attempt
        self.requests += 1
        return await self.delegate.handle_async_request(request)

    async def aclose(self):
        # Adapter clients are short lived; this transport belongs to the capture.
        pass

    async def close_pool(self):
        await self.delegate.aclose()


def request_plan(plan: dict[str, Any], dataset: dict[str, Any]) -> list[dict[str, Any]]:
    names = sorted({row["name"] for row in plan["entries"]})
    batches = [
        {
            "key": f"documents-{i // 10:03d}",
            "text_type": "document",
            "names": names[i : i + 10],
        }
        for i in range(0, len(names), 10)
    ]
    from app.nutrition.service import normalize_food_name

    batches += [
        {
            "key": row["id"],
            "text_type": "query",
            "names": [normalize_food_name(row["query"])],
        }
        for row in dataset["cases"]
    ]
    return batches


async def capture(
    dataset_path: Path, output: Path, *, allow_paid: bool, max_cost: Decimal
):
    if (
        not allow_paid
        or not max_cost.is_finite()
        or not Decimal(0) < max_cost <= Decimal("1.00")
    ):
        raise ContractError("explicit paid opt-in and approved CNY limit required")
    dataset = load_reviewed(dataset_path)
    plan = catalog_plan(dataset)
    if output.exists():
        raise ContractError(
            "capture output already exists; refusing accidental paid rerun"
        )
    settings = Settings(_env_file=None)
    if settings.app_env != "local" or settings.embedding_provider_mode != "dashscope":
        raise ContractError("real capture requires local DashScope configuration")
    validated = create_embedding_provider(settings)
    if not isinstance(validated, DashScopeEmbeddingProvider):
        raise ContractError("real embedding capture cannot use Fake Provider")
    if (
        settings.embedding_model != plan["embedding_model"]
        or settings.embedding_adapter_version != plan["adapter_version"]
        or settings.embedding_dimension != plan["embedding_dimension"]
    ):
        raise ContractError("embedding space differs from the approved catalog plan")
    if settings.embedding_input_cny_per_m != Decimal("0.5"):
        raise ContractError(
            "embedding price requires a newly verified capture snapshot"
        )
    per_attempt = settings.embedding_single_call_cap_cny
    assert per_attempt is not None
    transport = EmbeddingCaptureTransport(max_cost=max_cost, per_attempt=per_attempt)
    assert settings.dashscope_api_key is not None
    assert settings.embedding_period_cap_cny is not None
    provider = DashScopeEmbeddingProvider(
        api_key=settings.dashscope_api_key.get_secret_value(),
        model=plan["embedding_model"],
        dimension=1024,
        timeout_seconds=1.5,
        input_cny_per_m=Decimal("0.5"),
        single_call_cap_cny=per_attempt,
        period_cap_cny=settings.embedding_period_cap_cny,
        price_snapshot_version=settings.embedding_price_snapshot_version,
        budget_ledger=PostgresEmbeddingBudgetLedger(database_url=settings.database_url),
        transport=transport,
    )
    sources = source_hashes()
    dataset_hash = file_hash(dataset_path)
    payload = {
        "schema_version": "real-retrieval-capture.v1",
        "dataset_hash": dataset_hash,
        "source_hashes": sources,
        "plan": plan,
        "price_snapshot": {
            "version": settings.embedding_price_snapshot_version,
            "input_cny_per_m": "0.5",
            "verified_on": "2026-10-23",
            "source": "https://help.aliyun.com/zh/model-studio/text-embedding-synchronous-api",
        },
        "max_cost_cny": str(max_cost),
        "per_attempt_cny": str(per_attempt),
        "http_requests": 0,
        "reserved_cost_cny": "0",
        "cases": [],
    }
    # Durable partial evidence prevents an interrupted process from silently restarting paid work.
    output.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)

    def checkpoint():
        payload.update(
            http_requests=transport.requests, reserved_cost_cny=str(transport.reserved)
        )
        payload["evidence_hash"] = digest(
            {k: v for k, v in payload.items() if k != "evidence_hash"}
        )
        output.write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False))

    checkpoint()
    try:
        for spec in request_plan(plan, dataset):
            try:
                result = await provider.embed(
                    EmbeddingRequest(
                        names=tuple(spec["names"]),
                        text_type=spec["text_type"],
                        model_alias=plan["embedding_model"],
                    )
                )
                row = {**spec, "result": result.model_dump(mode="json"), "error": None}
            except ProviderCallError as error:
                row = {
                    **spec,
                    "result": None,
                    "error": {"code": error.code, "kind": error.kind.value},
                }
            payload["cases"].append(row)
            checkpoint()
    finally:
        checkpoint()
        await transport.close_pool()
    if sources != source_hashes() or dataset_hash != file_hash(dataset_path):
        raise ContractError("sources changed during real embedding capture")
    return payload


def load_capture(path: Path, dataset_path: Path) -> dict[str, Any]:
    value = json.loads(path.read_bytes())
    dataset = load_reviewed(dataset_path)
    plan = catalog_plan(dataset)
    if (
        value.get("schema_version") != "real-retrieval-capture.v1"
        or value.get("dataset_hash") != file_hash(dataset_path)
        or value.get("plan") != plan
        or value.get("source_hashes") != source_hashes()
        or value.get("evidence_hash")
        != digest({k: v for k, v in value.items() if k != "evidence_hash"})
    ):
        raise ContractError("invalid or stale real retrieval capture")
    if (
        not 0
        <= Decimal(value["reserved_cost_cny"])
        <= Decimal(value["max_cost_cny"])
        <= Decimal("1.00")
    ):
        raise ContractError("real capture exceeded approved embedding budget")
    if (
        type(value["http_requests"]) is not int
        or value["http_requests"] < 0
        or Decimal(value["per_attempt_cny"]) <= 0
        or Decimal(value["reserved_cost_cny"])
        != value["http_requests"] * Decimal(value["per_attempt_cny"])
    ):
        raise ContractError("real capture HTTP reservation accounting mismatch")
    specs = request_plan(plan, dataset)
    if [
        {k: row[k] for k in ("key", "text_type", "names")} for row in value["cases"]
    ] != specs:
        raise ContractError("incomplete real embedding capture")
    for row in value["cases"]:
        if (row["result"] is None) == (row["error"] is None):
            raise ContractError("capture must contain one outcome per request")
        if row["result"] is not None:
            result = EmbeddingResult.model_validate(row["result"])
            if (
                result.input_count != len(row["names"])
                or result.metadata.model_alias != plan["embedding_model"]
            ):
                raise ContractError("real embedding identity/count mismatch")
    return value
