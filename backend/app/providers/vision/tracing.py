"""Explicit vision debug projections; never serialize an image handle or response body."""

import re

from app.providers.vision.dto import VisionMealRequest, VisionMealResult


_UNSAFE_NAME = re.compile(
    r"https?://|file:|data:|base64|[A-Z]:\\|(?:^|\s)/\S"
    r"|\S+\.(?:jpe?g|png|webp)(?:$|[\s?])|\b[a-f0-9]{64}\b"
    r"|\bsk-[A-Za-z0-9_-]+|\b[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}\b",
    re.IGNORECASE,
)
_OPAQUE_BLOB = re.compile(r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{32,}={0,2}(?![A-Za-z0-9+/=])")


def vision_input_summary(request: object) -> dict[str, object] | None:
    if not isinstance(request, VisionMealRequest):
        return None
    # Copy only non-identifying properties; the DTO also contains locator/digest/request IDs.
    return {
        "mime_type": request.image.mime_type,
        "width": request.image.width,
        "height": request.image.height,
        "byte_size": request.image.byte_size,
        "prompt_version": _version(request.prompt_version, "vision-meal"),
        "schema_version": _version(request.schema_version, "vision-provider"),
    }


def vision_output_summary(result: object) -> dict[str, object] | None:
    if not isinstance(result, VisionMealResult):
        return None
    return {"items": [
        {
            "food_name": (
                "[内容已隐藏]" if _UNSAFE_NAME.search(item.food_name) or _OPAQUE_BLOB.search(item.food_name)
                else item.food_name
            ),
            "estimated_grams": float(item.estimated_grams) if item.estimated_grams is not None else None,
            "confidence": float(item.confidence),
        }
        for item in result.items[:20]
    ]}


def _version(value: str, prefix: str) -> str:
    # Validated DTO strings are bounded but may still contain arbitrary caller text.
    return value if re.fullmatch(re.escape(prefix) + r"\.v[0-9]{1,4}(?:\.[0-9]{1,4})?", value) else "[内容已隐藏]"
