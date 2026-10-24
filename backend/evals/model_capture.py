"""Paid capture runs outside APP_ENV=test; replay never opens a model connection."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

from app.core.config import Settings
from app.providers.reasoning.deepseek import DeepSeekReasoningModelProvider
from app.providers.reasoning.dto import (
    ParseMealRequest,
    ParseMealResult,
    ProviderCallError,
    ProviderFailureKind,
)
from app.providers.reasoning.factory import create_reasoning_provider
from app.providers.reasoning.fake import FakeReasoningModelProvider
from evals.contracts import (
    ContractError,
    digest,
    file_hash,
    load_dataset,
    source_hashes,
)
from evals.reporting import write_report


class BudgetTransport(httpx.AsyncBaseTransport):
    """Enforce HTTP attempts and conservative preflight spend, including adapter retries."""

    def __init__(
        self,
        *,
        max_requests: int,
        max_cost: Decimal,
        input_price: Decimal,
        output_price: Decimal,
    ) -> None:
        self.delegate = httpx.AsyncHTTPTransport()
        self.max_requests = max_requests
        self.max_cost = max_cost
        self.input_price = input_price
        self.output_price = output_price
        self.requests = 0
        self.reserved = Decimal(0)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        body = await request.aread()
        data = json.loads(body)
        # Byte count plus protocol allowance deliberately overestimates input tokens.
        reserve = (
            Decimal(len(body) + 4096) * self.input_price
            + Decimal(data["max_output_tokens"]) * self.output_price
        ) / 1_000_000
        if (
            self.requests >= self.max_requests
            or self.reserved + reserve > self.max_cost
        ):
            raise ProviderCallError(
                kind=ProviderFailureKind.PERMANENT,
                code="EVAL_CAPTURE_BUDGET",
                safe_message="Evaluation capture budget exhausted.",
            )
        self.requests += 1
        self.reserved += reserve
        return await self.delegate.handle_async_request(request)

    async def aclose(self) -> None:
        # The adapter owns short-lived clients; the capture owns the shared pool.
        pass

    async def close_pool(self) -> None:
        await self.delegate.aclose()


async def capture(
    dataset_path: Path,
    output: Path,
    *,
    allow_paid: bool,
    max_requests: int,
    max_cost: Decimal,
) -> dict[str, Any]:
    if not allow_paid or not max_cost.is_finite() or max_cost <= 0 or max_requests <= 0:
        raise ContractError(
            "explicit paid opt-in, positive request and cost limits required"
        )
    dataset_hash = file_hash(dataset_path)
    dataset = load_dataset(dataset_path)
    if dataset.evidence != "independently_reviewed":
        raise ContractError("capture requires independently reviewed model labels before any paid request")
    settings = Settings(_env_file=None)
    if settings.app_env != "local" or settings.reasoning_provider_mode != "deepseek":
        raise ContractError(
            "capture requires APP_ENV=local and REASONING_PROVIDER_MODE=deepseek"
        )
    create_reasoning_provider(
        settings
    )  # Same fail-closed credential/model/price validation as production.
    transport = BudgetTransport(
        max_requests=max_requests,
        max_cost=max_cost,
        input_price=settings.deepseek_input_usd_per_m,
        output_price=settings.deepseek_output_usd_per_m,
    )
    provider = DeepSeekReasoningModelProvider(
        api_key=settings.deepseek_api_key.get_secret_value(),
        model=settings.deepseek_model,
        timeout_seconds=20,
        price_snapshot={
            "input_usd_per_m": settings.deepseek_input_usd_per_m,
            "output_usd_per_m": settings.deepseek_output_usd_per_m,
        },
        transport=transport,
    )
    sources = source_hashes()
    rows = []
    try:
        for case in dataset.cases:
            try:
                result = await provider.parse_meal(
                    ParseMealRequest(meal_description=case.user_input)
                )
                rows.append(
                    {
                        "case_id": case.id,
                        "result": result.model_dump(mode="json"),
                        "error": None,
                    }
                )
            except ProviderCallError as error:
                rows.append(
                    {
                        "case_id": case.id,
                        "result": None,
                        "error": {"kind": error.kind.value, "code": error.code},
                    }
                )
    finally:
        await transport.close_pool()
    if source_hashes() != sources or file_hash(dataset_path) != dataset_hash:
        raise ContractError("implementation changed during capture")
    payload = {
        "schema_version": "agent-model-capture.v1",
        "dataset_hash": dataset_hash,
        "source_hashes": sources,
        "model": settings.deepseek_model,
        "price_version": settings.deepseek_price_snapshot_version,
        "max_requests": max_requests,
        "max_cost_usd": str(max_cost),
        "http_requests": transport.requests,
        "reserved_cost_usd": str(transport.reserved),
        "cases": rows,
    }
    payload["evidence_hash"] = digest(payload)
    write_report(payload, output)
    return payload


def replay_providers(
    path: Path, dataset_path: Path
) -> dict[str, FakeReasoningModelProvider]:
    payload = json.loads(path.read_bytes())
    if (
        set(payload)
        != {
            "schema_version",
            "dataset_hash",
            "source_hashes",
            "model",
            "price_version",
            "http_requests",
            "max_requests",
            "max_cost_usd",
            "reserved_cost_usd",
            "cases",
            "evidence_hash",
        }
        or payload["schema_version"] != "agent-model-capture.v1"
        or payload["dataset_hash"] != file_hash(dataset_path)
        or payload["source_hashes"] != source_hashes()
        or payload["evidence_hash"]
        != digest({k: v for k, v in payload.items() if k != "evidence_hash"})
    ):
        raise ContractError("invalid or stale model capture")
    if (
        type(payload["http_requests"]) is not int
        or type(payload["max_requests"]) is not int
        or not 0 <= payload["http_requests"] <= payload["max_requests"]
        or not Decimal(payload["reserved_cost_usd"]).is_finite()
        or not Decimal(payload["max_cost_usd"]).is_finite()
        or not 0
        <= Decimal(payload["reserved_cost_usd"])
        <= Decimal(payload["max_cost_usd"])
    ):
        raise ContractError("capture request or spend budget mismatch")
    dataset = load_dataset(dataset_path)
    if dataset.evidence == "synthetic" or [c.id for c in dataset.cases] != [
        r["case_id"] for r in payload["cases"]
    ]:
        raise ContractError("capture case coverage mismatch")
    providers = {}
    for row in payload["cases"]:
        if set(row) != {"case_id", "result", "error"} or (row["result"] is None) == (
            row["error"] is None
        ):
            raise ContractError("invalid captured outcome")
        provider = FakeReasoningModelProvider()
        if row["result"] is not None:
            result = ParseMealResult.model_validate(row["result"])
            if result.metadata.model_alias != payload["model"]:
                raise ContractError("capture model mismatch")
            provider.queue_parse_result(
                result.value,
                usage=result.metadata.usage,
                latency_ms=result.metadata.latency_ms,
                model_alias=result.metadata.model_alias,
            )
        else:
            # A captured failure is terminal in offline replay; never fabricate a retry response.
            provider.queue_parse_error(
                kind=ProviderFailureKind.PERMANENT, code="CAPTURED_PROVIDER_FAILURE"
            )
        providers[row["case_id"]] = provider
    return providers
