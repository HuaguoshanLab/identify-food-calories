"""Transport-only tests for Qwen-VL's retry, structure and accounting boundary."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.images.schemas import ValidatedImageReference
from app.providers.reasoning.dto import ProviderCallError, ProviderFailureKind
from app.providers.vision.dto import VisionMealRequest
from app.providers.vision.qwen import MIN_PIXELS, VISION_JSON_CONTRACT, QwenPriceTier, QwenVisionModelProvider


def _request() -> VisionMealRequest:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    return VisionMealRequest(
        image=ValidatedImageReference(digest_sha256="a" * 64, mime_type="image/jpeg", width=12, height=8, byte_size=12, locator="b" * 32 + ".jpg", created_at=now, expires_at=now + timedelta(minutes=5)),
        model_alias="qwen-vl-test", pixel_budget=100_000, request_key="safe-request-key",
    )


def _provider(transport: httpx.AsyncBaseTransport) -> QwenVisionModelProvider:
    return QwenVisionModelProvider(
        api_key="secret-key", model="qwen-vl-test", endpoint="https://qwen.example/v1/chat/completions",
        timeout_seconds=20, max_pixels=20_000_000, price_tiers=(QwenPriceTier(32_000, "0.15", "1.5"), QwenPriceTier(128_000, "0.3", "3"), QwenPriceTier(256_000, "0.6", "6")),
        image_loader=lambda reference: b"normalized-image-bytes", transport=transport,
    )


def _success(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, request=request, headers={"x-request-id": "provider-request"}, json={
        "id": "ignored-id", "choices": [{"message": {"content": json.dumps({"items": [{"item_id": "rice", "food_name": "米饭", "estimated_grams": "120", "confidence": "0.8"}]})}}],
        "usage": {"prompt_tokens": 20, "completion_tokens": 5, "prompt_tokens_details": {"image_tokens": 7}},
    })


def test_qwen_request_is_non_thinking_json_and_retries_one_safe_transient_response() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(429, request=request, json={"error": {"message": "hidden"}})
        return _success(request)

    result = asyncio.run(_provider(httpx.MockTransport(handler)).analyze_meal_image(_request()))

    assert len(requests) == 2
    sent = json.loads(requests[-1].content)
    assert sent["enable_thinking"] is False
    assert sent["response_format"] == {"type": "json_object"}
    assert sent["messages"][0]["content"][1]["text"] == VISION_JSON_CONTRACT
    assert 'food_name "辣椒炒肉"' in sent["messages"][0]["content"][1]["text"]
    assert '"estimated_grams":number or null' in sent["messages"][0]["content"][1]["text"]
    image_part = sent["messages"][0]["content"][0]
    assert image_part["min_pixels"] == MIN_PIXELS
    assert image_part["max_pixels"] == 100_000
    assert set(image_part["image_url"]) == {"url"}
    assert sent["temperature"] == 0.1
    assert sent["messages"][0]["content"][0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert requests[-1].headers["x-request-id"] == "safe-request-key"
    assert result.metadata.provider_request_id == "provider-request"
    assert result.metadata.usage.image_tokens == 7
    assert result.metadata.usage.prompt_tokens == 13
    assert str(result.metadata.usage.cost_cny) == "0.0000105"
    assert result.metadata.prompt_version == "vision-meal.v11"
    assert result.metadata.schema_version == "vision-provider.v7"
    assert '"heaped":true' in VISION_JSON_CONTRACT and "ALL layers" in VISION_JSON_CONTRACT
    assert '"cuts":{"count":integer,"diameter_mm":integer,"length_mm":integer}' in VISION_JSON_CONTRACT
    assert result.items[0].cuts is None and not result.items[0].heaped
    assert '"volume_ml":integer or null' in VISION_JSON_CONTRACT
    assert '"footprint":{"area_cm2":integer,"depth_mm":integer} or null' in VISION_JSON_CONTRACT
    assert "closest alternative" in VISION_JSON_CONTRACT
    assert result.items[0].footprint is None
    assert "thin coating" in VISION_JSON_CONTRACT
    assert "full-length strips" in VISION_JSON_CONTRACT
    assert result.items[0].volume_ml is None
    assert '"pieces":{"count":integer}' in VISION_JSON_CONTRACT
    assert '"hidden_count":integer' in VISION_JSON_CONTRACT
    assert "grams_each" not in VISION_JSON_CONTRACT
    assert result.items[0].portion_confidence is None


@pytest.mark.parametrize("item", [
    {"pieces": {"count": -1, "grams_each": 4}},
    {"pieces": {"count": 8, "hidden_count": -1}},
    {"pieces": {"count": 8, "hidden_count": True}},
    {"pieces": {"count": 8, "hidden_count": 1.5}},
    {"pieces": {"count": 8, "hidden_count": 2001}},
    {"pieces": {"count": True, "grams_each": 4}},
    {"pieces": {"count": 8, "grams_each": "NaN"}},
    {"pieces": {"count": 8, "grams_each": 1, "kcal": 40}},
    {"pieces": {"count": 8, "grams_each": 1}},
    {"pieces": {"count": 1.5}}, {"pieces": {"count": 2001}},
    {"volume_ml": -1}, {"volume_ml": True}, {"volume_ml": 1.2}, {"volume_ml": 4001},
    {"footprint": {"area_cm2": 0, "depth_mm": 12}},
    {"footprint": {"area_cm2": 50}},
    {"footprint": {"area_cm2": 50, "depth_mm": True}},
    {"footprint": {"area_cm2": 5.1, "depth_mm": 10}},
    {"footprint": {"area_cm2": 50, "depth_mm": 301}},
    {"footprint": {"area_cm2": 50, "depth_mm": 22, "kcal": 17}},
    {"heaped": 1}, {"heaped": "true"},
    {"cuts": {"count": 4, "diameter_mm": 22}},
    {"cuts": {"count": 0, "diameter_mm": 22, "length_mm": 25}},
    {"cuts": {"count": 20, "diameter_mm": 101, "length_mm": 25}},
    {"cuts": {"count": 4, "diameter_mm": 22, "length_mm": True}},
    {"cuts": {"count": 4, "diameter_mm": 20.5, "length_mm": 20}},
    {"cuts": {"count": 4, "diameter_mm": 20, "length_mm": 25, "kcal": 100}},
    {"portion_confidence": 1.2}, {"review": "untrusted"},
])
def test_qwen_rejects_unsafe_portion_evidence(item):
    def respond(request):
        output = {"item_id": "a", "food_name": "饺子", "confidence": 0.9, **item}
        return httpx.Response(200, request=request, json={
            "choices": [{"message": {"content": json.dumps({"items": [output]})}}],
            "usage": {"prompt_tokens": 30, "completion_tokens": 15},
        })

    with pytest.raises(ProviderCallError) as error:
        asyncio.run(_provider(httpx.MockTransport(respond)).analyze_meal_image(_request()))
    assert error.value.code == "PROVIDER_SCHEMA_INVALID"
    assert error.value.kind == ProviderFailureKind.PERMANENT


def test_qwen_does_not_overwrite_duplicate_ids_in_a_mixed_plate():
    def respond(request):
        items = [{"item_id": "same", "food_name": name, "confidence": 0.9} for name in ("小笼包", "酸奶")]
        return httpx.Response(200, request=request, json={
            "choices": [{"message": {"content": json.dumps({"items": items})}}],
            "usage": {"prompt_tokens": 30, "completion_tokens": 15},
        })

    with pytest.raises(ProviderCallError) as error:
        asyncio.run(_provider(httpx.MockTransport(respond)).analyze_meal_image(_request()))
    assert error.value.code == "PROVIDER_SCHEMA_INVALID"
    assert error.value.kind == ProviderFailureKind.PERMANENT


@pytest.mark.parametrize(
    "response_factory",
    [
        lambda request: httpx.Response(200, request=request, json={"choices": [{"message": {"content": "{}"}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}),
        lambda request: httpx.Response(200, request=request, json={"choices": [{"message": {"content": '{"items":[{"item_id":"x","food_name":"x","confidence":"1","unexpected":true}]}'}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}),
    ],
)
def test_qwen_rejects_invalid_json_or_schema_without_exposing_response(response_factory: object) -> None:
    provider = _provider(httpx.MockTransport(response_factory))

    with pytest.raises(ProviderCallError) as error:
        asyncio.run(provider.analyze_meal_image(_request()))

    assert error.value.kind is ProviderFailureKind.PERMANENT
    assert error.value.code == "PROVIDER_SCHEMA_INVALID"


def test_qwen_rejects_permanent_http_errors_and_never_retries_unknown_transport_outcome() -> None:
    calls = 0

    def timeout(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("unknown", request=request)

    with pytest.raises(ProviderCallError) as unknown:
        asyncio.run(_provider(httpx.MockTransport(timeout)).analyze_meal_image(_request()))
    assert unknown.value.kind is ProviderFailureKind.OUTCOME_UNKNOWN
    assert calls == 1

    with pytest.raises(ProviderCallError) as rejected:
        asyncio.run(_provider(httpx.MockTransport(lambda request: httpx.Response(400, request=request))).analyze_meal_image(_request()))
    assert rejected.value.kind is ProviderFailureKind.PERMANENT
    assert rejected.value.code == "PROVIDER_REQUEST_REJECTED"


def test_qwen_caps_default_pixel_budget_to_qwen3_supported_limit() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        pixels = json.loads(request.content)["messages"][0]["content"][0]["max_pixels"]
        if pixels > 16_777_216:
            return httpx.Response(400, request=request)
        return _success(request)

    result = asyncio.run(_provider(httpx.MockTransport(handler)).analyze_meal_image(
        _request().model_copy(update={"pixel_budget": 20_000_000})
    ))

    assert result.items[0].food_name == "米饭"
    assert len(requests) == 1
    assert json.loads(requests[0].content)["messages"][0]["content"][0]["max_pixels"] == 16_777_216


@pytest.mark.parametrize(("width", "height", "budget", "floor"), [
    (640, 480, 20_000_000, 1_048_576),
    (640, 480, 320_000, 320_000),
    (320, 240, 20_000_000, 307_200),
    (500, 500, MIN_PIXELS, MIN_PIXELS),
    (2048, 1536, 20_000_000, 1_048_576),
])
def test_vision_detail_budget_keeps_one_original_image_on_the_content_item(width, height, budget, floor):
    import base64

    received = []

    def handler(request):
        received.append(json.loads(request.content))
        return _success(request)

    req = _request()
    req = req.model_copy(update={
        "pixel_budget": budget,
        "image": req.image.model_copy(update={"width": width, "height": height}),
    })
    asyncio.run(_provider(httpx.MockTransport(handler)).analyze_meal_image(req))
    body, = received
    photo, prompt = body["messages"][0]["content"]
    assert prompt["text"] == VISION_JSON_CONTRACT
    assert photo["type"] == "image_url" and photo["min_pixels"] == floor
    assert photo["max_pixels"] == min(budget, 16_777_216)
    assert set(photo["image_url"]) == {"url"}
    assert base64.b64decode(photo["image_url"]["url"].split(",")[1]) == b"normalized-image-bytes"


def test_impossible_visual_budget_never_sends_an_image():
    provider = _provider(httpx.MockTransport(lambda _: pytest.fail("should not send any request")))
    with pytest.raises(ProviderCallError) as failure:
        asyncio.run(provider.analyze_meal_image(_request().model_copy(update={"pixel_budget": MIN_PIXELS - 1})))
    assert failure.value.code == "VISION_PIXEL_BUDGET_EXCEEDED"


def test_qwen_classifies_unavailable_model_without_retry_or_vendor_message(caplog: pytest.LogCaptureFixture) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(404, request=request, json={"error": {
            "code": "model_not_found", "message": "private-vendor-message secret-key",
        }})

    with pytest.raises(ProviderCallError) as failure:
        asyncio.run(_provider(httpx.MockTransport(handler)).analyze_meal_image(_request()))

    assert failure.value.kind is ProviderFailureKind.PERMANENT
    assert failure.value.code == "VISION_MODEL_UNAVAILABLE"
    assert calls == 1
    assert "private-vendor-message" not in str(failure.value) + caplog.text
    assert "secret-key" not in str(failure.value) + caplog.text
