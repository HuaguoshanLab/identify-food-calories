"""Vision observations expose explicit summaries without image handles or raw responses."""

import asyncio
import json
from decimal import Decimal

import httpx
import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.core.config import Settings
from app.core.tracing import create_tracing_runtime, tracing_scope
from app.providers.reasoning.dto import ProviderCallError
from app.providers.vision.dto import VisionMealItemDTO
from app.providers.vision.fake import FakeVisionModelProvider
from tests.test_qwen_vision_provider import _provider, _request
from tests.unit.test_tracing_coverage import Client, runtime


def result_item(name="米饭"):
    return VisionMealItemDTO(
        item_id="private-item-reference", food_name=name, estimated_grams=Decimal("120"),
        confidence=Decimal("0.8"), preparation="private-preparation", portion_clue="private-portion-clue",
        volume_ml=234, footprint={"area_cm2": 77, "depth_mm": 23},
        heaped=True, cuts={"count": 15, "diameter_mm": 27, "length_mm": 29},
    )


def provider_for(kind, item):
    if kind == "fake":
        provider = FakeVisionModelProvider()
        provider.queue_result([item])
        return provider

    def handle(request):
        assert json.loads(request.content)["messages"][0]["content"][0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        return httpx.Response(200, json={
            "choices": [{"message": {"content": json.dumps({"items": [item.model_dump(mode="json")]})}}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 5, "prompt_tokens_details": {"image_tokens": 7}},
        })

    return _provider(httpx.MockTransport(handle))


@pytest.mark.parametrize("kind", ["fake", "qwen"])
def test_vision_exports_allowlisted_input_and_cleaned_result_without_mutating_business(kind):
    client = Client()
    item = result_item("米饭 user@example.test 13800138000 Bearer private-token")
    request = _request()
    with tracing_scope(runtime(client)):
        result = asyncio.run(provider_for(kind, item).analyze_meal_image(request=request))
    record, = client.records
    assert record["as_type"] == "generation"
    inputs = [update["input"] for update in record["updates"] if "input" in update]
    outputs = [update["output"] for update in record["updates"] if "output" in update]
    assert inputs == [{"mime_type": "image/jpeg", "width": 12, "height": 8, "byte_size": 12,
                       "prompt_version": "vision-meal.v11", "schema_version": "vision-provider.v7"}]
    assert outputs == [{"items": [{"food_name": "米饭 [email redacted] [phone redacted] Bearer [redacted]",
                                  "estimated_grams": 120.0, "confidence": 0.8}]}]
    assert result.items[0] == item
    text = str(record)
    for forbidden in (request.image.locator, request.image.digest_sha256, request.request_key,
                      "normalized-image-bytes", "base64", "image_url", "private-token", "user@example.test",
                      "13800138000", "private-item-reference", "private-preparation", "private-portion-clue",
                      "area_cm2", "depth_mm", "footprint", "volume_ml", "heaped", "cuts", "diameter_mm", "length_mm"):
        assert forbidden not in text
    metrics = next(update for update in record["updates"] if "usage_details" in update)
    assert metrics["metadata"]["cost.currency"] == "CNY"
    assert "cost_details" not in metrics


@pytest.mark.parametrize("name", [
    "https://images.example.test/private.jpg?token=secret",
    "file:///private/tmp/private.jpg", "/private/tmp/private.jpg", "C:\\private\\private.jpg",
    "data:image/png;base64,aW1hZ2UtYnl0ZXM=", "b" * 32 + ".jpg", "a" * 64,
    "aW1hZ2UtYnl0ZXMtaW1hZ2UtYnl0ZXMtaW1hZ2UtYnl0ZXM=", "sk-private-credential",
    "米饭 aW1hZ2UtYnl0ZXMtaW1hZ2UtYnl0ZXMtaW1hZ2UtYnl0ZXM=",
])
def test_vision_omits_image_references_blobs_and_credentials_inside_model_food_name(name):
    client = Client()
    with tracing_scope(runtime(client)):
        result = asyncio.run(provider_for("fake", result_item(name)).analyze_meal_image(_request()))
    assert result.items[0].food_name == name
    record, = client.records
    output = next(update["output"] for update in record["updates"] if "output" in update)
    assert output["items"][0]["food_name"] == "[内容已隐藏]"
    assert name not in str(record)


def test_vision_preserves_unknown_portion_and_omits_arbitrary_version_text():
    client = Client()
    item = result_item().model_copy(update={"estimated_grams": None})
    request = _request().model_copy(update={"prompt_version": "private-prompt-reference", "schema_version": "private-schema-reference"})
    with tracing_scope(runtime(client)):
        asyncio.run(provider_for("fake", item).analyze_meal_image(request))
    record, = client.records
    output = next(update["output"] for update in record["updates"] if "output" in update)
    assert output["items"][0]["estimated_grams"] is None
    assert "private-" not in str(record)


@pytest.mark.parametrize("failure", ["invalid_json", "http", "timeout"])
def test_failed_vision_keeps_safe_input_without_fabricating_output_or_copying_error(failure):
    client = Client()

    def handle(request):
        if failure == "timeout":
            raise httpx.ReadTimeout("private vendor error", request=request)
        if failure == "http":
            return httpx.Response(400, json={"error": {"message": "private vendor error"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "private vendor error"}}]})

    with tracing_scope(runtime(client)):
        with pytest.raises(ProviderCallError):
            asyncio.run(_provider(httpx.MockTransport(handle)).analyze_meal_image(_request()))
    record, = client.records
    assert any("input" in update for update in record["updates"])
    assert not any("output" in update for update in record["updates"])
    assert "private" not in str(record)


def test_phoenix_does_not_export_vision_payloads():
    exporter = InMemorySpanExporter()
    tracing = create_tracing_runtime(Settings(
        _env_file=None, tracing_enabled=True, tracing_collector_endpoint="https://collector.example/v1/traces",
        tracing_hmac_key="test", tracing_service_name="test", tracing_service_version="test",
    ), exporter=exporter)
    try:
        with tracing_scope(tracing):
            asyncio.run(provider_for("fake", result_item("米饭")).analyze_meal_image(_request()))
        span, = exporter.get_finished_spans()
        assert span.name == "agent.vision"
        assert span.attributes["status.code"] == "completed"
        assert "米饭" not in str(dict(span.attributes))
        assert not ({"input", "output", "mime_type", "width", "image"} & set(span.attributes))
    finally:
        tracing.shutdown()


@pytest.mark.parametrize("failure", ["start", "update", "exit"])
def test_vision_exporter_failure_never_changes_model_result(failure):
    client = Client(failure)
    item = result_item()
    with tracing_scope(runtime(client)):
        result = asyncio.run(provider_for("fake", item).analyze_meal_image(_request()))
    assert result.items == [item]


@pytest.mark.parametrize("field", ["input_summary", "output_summary"])
def test_broken_debug_projection_preserves_result_and_metrics(field):
    from app.core.tracing import traced

    def broken(_):
        raise ValueError("private projection failure")

    class Service:
        @traced("test.operation", **{field: broken})
        def run(self, request):
            return "unchanged result"

    client = Client()
    with tracing_scope(runtime(client)):
        assert Service().run("private request") == "unchanged result"
    record, = client.records
    assert any(update.get("metadata", {}).get("status.code") == "completed" for update in record["updates"])
    assert "private" not in str(record)
