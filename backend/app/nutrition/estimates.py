"""Validate model serving totals. Only subsequent weight edits rescale them."""

from decimal import Decimal

SOURCE = "ai-estimate.v1"
RULE = "serving.v1"
METRICS = ("energy_kcal", "protein_g", "fat_g", "carbohydrate_g")


def validate_serving(values: dict[str, Decimal], grams: Decimal) -> dict[str, Decimal]:
    if not grams.is_finite() or not 0 < grams <= 2000 or set(values) != set(METRICS):
        raise ValueError("invalid portion or incomplete estimates")
    if any(not value.is_finite() or value < 0 for value in values.values()):
        raise ValueError("invalid estimate")
    energy, protein, fat, carb = (values[key] for key in METRICS)
    if energy > 9 * grams or protein + fat + carb > grams + Decimal("0.1"):
        raise ValueError("impossible mass or energy")
    if abs(energy - 4 * (protein + carb) - 9 * fat) > max(Decimal(1), grams / 2):
        raise ValueError("inconsistent serving nutrition")
    return {key: value.quantize(Decimal("0.1")) for key, value in values.items()}


def resize(snapshot: dict[str, str], grams: Decimal) -> dict[str, Decimal]:
    original = Decimal(snapshot["grams"])
    if not 0 < original <= 2000 or not 0 < grams <= 2000:
        raise ValueError("invalid snapshot weight")
    return {key: (Decimal(snapshot[key]) * grams / original).quantize(Decimal("0.1"))
            for key in METRICS}
