"""Validate serving totals before reconciling visual weights or applying user edits."""

from decimal import ROUND_DOWN, Decimal, DecimalException
from typing import Literal

from app.nutrition.household import bulk_density_reference, kernel_weight_range

SOURCE = "ai-estimate.v1"
RULE = "serving.v1"
METRICS = ("energy_kcal", "protein_g", "fat_g", "carbohydrate_g")


def weight_conflict(whole: Decimal | None, counted: Decimal) -> bool:
    """Compare positive edible masses symmetrically, allowing rounding and size variation."""
    return whole is not None and max(whole, counted) > min(whole, counted) * Decimal("1.5")


def _mass_midpoint(whole: Decimal, counted: Decimal) -> Decimal:
    return (whole * counted).sqrt().quantize(Decimal("0.1")) or whole


def reconcile_count(whole: Decimal, counted: Decimal) -> tuple[Decimal, bool]:
    """Give comparable estimates equal weight on a ratio scale. Flag discordant counts."""
    if any(not w.is_finite() or not 0 < w <= 2000 for w in (whole, counted)):
        raise ValueError("invalid visual portion")
    if weight_conflict(whole, counted):
        # A cut piece may have been counted as a whole food. Keep the
        # estimate that saw its size until we can assess the impact.
        return whole, True
    if whole == counted:
        return whole, False
    return _mass_midpoint(whole, counted), False


def visual_weight(
    whole: Decimal | None, pieces: tuple[int, Decimal] | None,
) -> tuple[Decimal | None, bool]:
    """Support providers with explicit unit mass, without assuming an independent measurement."""
    if pieces is None:
        return whole, False
    count, grams_each = pieces
    counted = count * grams_each
    if not 0 < counted <= 2000:
        # A decimal or unit error is not a basis for silently clipping a portion.
        return None, True
    if whole is not None and count == 1:
        return whole, weight_conflict(whole, counted)
    grams = counted.quantize(Decimal("0.1"))
    if not grams:
        return None, True
    return grams, weight_conflict(whole, grams)


def high_impact_portion(
    grams: Decimal, kcal: Decimal, confidence: Decimal | None, *, corroborated: bool = False,
) -> bool:
    """Prioritize checks by potential error, independent of the food's name."""
    # Dense foods can shift a meal by >=120 kcal for a 30 g error. Also flag
    # large servings if their separate visual scale estimate is uncertain.
    return (not corroborated and kcal >= 120 and kcal >= 4 * grams) or (
        confidence is not None and (confidence < Decimal("0.60")
                                    or (kcal >= 300 and confidence < Decimal("0.80")))
    )


def _check_kernel_mass(name: str, count: int, grams: Decimal, kcal: Decimal) -> Decimal:
    """Treat typical unit size as a second estimate, never an exact measurement."""
    limits = kernel_weight_range(name, count)
    if limits is None:
        return grams
    typical = min(max(grams, limits[0]), limits[1])
    if weight_conflict(grams, typical) or abs(grams - typical) * kcal > 120 * grams:
        return grams
    return _mass_midpoint(grams, typical)


def reliable_visual_portion(identity: Decimal | None, confidence: Decimal | None) -> bool:
    return (identity is not None and identity >= Decimal("0.90")
            and confidence is not None and confidence >= Decimal("0.80"))


def footprint_volume(area_cm2: int, depth_mm: int) -> int | None:
    """Project a rough footprint into mL. Ignore a dimensionally implausible product."""
    ml = (area_cm2 * depth_mm + 5) // 10
    return ml if 5 <= ml <= 4000 else None


def minor_count_dispute(
    count: int, counted_g: Decimal, counted_kcal: Decimal, photo_g: Decimal, photo_kcal: Decimal,
) -> tuple[Decimal, Decimal] | None:
    """Bound both candidates, not just their difference. Both servings must already be validated."""
    if (count < 2 or min(counted_g, photo_g) <= 0 or max(counted_g, photo_g) > min(20, 5 * count)
            or min(counted_kcal, photo_kcal) <= 0 or max(counted_kcal, photo_kcal) > 15
            or counted_kcal > 2 * counted_g or photo_kcal > 2 * photo_g):
        return None
    return abs(counted_g - photo_g), abs(counted_kcal - photo_kcal)


def small_meal_impact(
    differences: list[tuple[Decimal, Decimal]], other_servings: list[tuple[Decimal, Decimal]],
) -> bool:
    """Only relax a tiny side dish. Exclude other disagreements from the denominator."""
    if not differences or not other_servings:
        return False
    weight = sum(d[0] for d in differences)
    energy = sum(d[1] for d in differences)
    return (weight <= 12 and energy <= 10 and weight * 10 <= sum(g for g, _ in other_servings)
            and energy * 10 <= sum(k for _, k in other_servings))


def _cup_mass(volume_ml: int | None, cup_grams: Decimal | None) -> Decimal | None:
    if (volume_ml is None or not 5 <= volume_ml <= 4000 or cup_grams is None
            or not cup_grams.is_finite() or not 15 <= cup_grams <= 375):
        return None
    return volume_ml * cup_grams / 250


def _check_pile(
    counted: Decimal, visual: Decimal, measured: Decimal | None, grams: Decimal, kcal: Decimal,
) -> Decimal:
    """Nudge a reliable count only where the footprint and visual mass agree on direction."""
    if measured is None or measured > 2000 or weight_conflict(visual, measured):
        return counted
    middle = sorted((counted, visual, measured))[1]
    if middle == counted or max(middle, counted) > 2 * min(middle, counted):
        return counted
    adjusted = _mass_midpoint(counted, middle)
    if abs(adjusted - grams) * kcal > 100 * grams or abs(adjusted - visual) > abs(counted - visual):
        return counted
    return adjusted


def _check_cuts(grams: Decimal, kcal: Decimal, reference: Decimal) -> tuple[Decimal, bool]:
    """Visible solids can support a larger serving. Their count cannot bound a hidden layer above."""
    if not reference.is_finite() or not 0 < reference <= 2000 or reference > 4 * grams:
        return grams, True
    if reference <= grams:
        return grams, weight_conflict(grams, reference)
    # A repeated piece supplies two measurable dimensions, but both use the same
    # uncertain image scale. Shrink the reference towards the whole-photo estimate.
    target = (grams * reference * reference) ** (Decimal(1) / 3)
    limit = min(grams * Decimal("2.5"), grams + 100)
    if kcal > 0:
        limit = min(limit, grams + 100 * grams / kcal)
    adjusted = min(target, limit).quantize(Decimal("0.1"), rounding=ROUND_DOWN)
    return max(grams, adjusted), adjusted > grams


def _check_measure(
    grams: Decimal, kcal: Decimal, *, strip_grams: Decimal | None,
    volume_ml: int | None, cup_grams: Decimal | None, geometry_ml: int | None, food_name: str,
) -> tuple[Decimal, bool]:
    """Check an existing visual estimate. A measure alone never supplies a missing serving."""
    if strip_grams is not None:
        if (volume_ml is not None or geometry_ml is not None
                or not strip_grams.is_finite() or not 0 < strip_grams <= 2000
                or weight_conflict(grams, strip_grams) or abs(grams - strip_grams) * kcal > 100 * grams):
            return grams, True
        return strip_grams, strip_grams != grams
    scooped = _cup_mass(volume_ml, cup_grams)
    geometric = _cup_mass(geometry_ml, cup_grams)
    measured = scooped or geometric
    if measured is None:
        return grams, False
    if measured > 2000 or (geometric is not None and geometric > 2000):
        return grams, True
    both = scooped is not None and geometric is not None
    if scooped is not None and geometric is not None:
        # These are correlated readings of one photo. They get one joint vote,
        # not two. Incompatible volumes cannot displace the primary estimate.
        if weight_conflict(scooped, geometric):
            return grams, True
        measured = _mass_midpoint(scooped, geometric)
        # Both volumes share one density. Agreement on volume cannot
        # validate a cup that would make a plausibly sized serving much
        # lighter. A conflicting reference only vetoes a reduction.
        if measured < grams and cup_grams is not None:
            density = bulk_density_reference(food_name)
            if (density is not None and weight_conflict(cup_grams, 250 * density)
                    and grams * cup_grams <= measured * 250 * density):
                return grams, True
    low, high = sorted((grams, measured))
    if high > 2 * low:
        if not both or high > 3 * low:
            return grams, True
        # A large mass discrepancy needs BOTH volume cues. Give the photo
        # twice the weight of the combined volume on the logarithmic scale.
        merged = (grams * grams * measured) ** (Decimal(1) / 3)
        merged = merged.quantize(Decimal("0.1"))
    else:
        merged = _mass_midpoint(grams, measured)
    delta = abs(merged - grams)
    if merged <= 0 or delta > 100 or delta * kcal > 100 * grams:
        return grams, True
    return merged, weight_conflict(grams, measured) or delta * kcal > 60 * grams


def assess_visual_portion(
    grams: Decimal, kcal: Decimal, *, identity: Decimal | None, confidence: Decimal | None,
    count: int | None = None, visual_grams: Decimal | None = None,
    hidden_count: int = 0, whole_units: bool = False, food_name: str = "",
    strip_grams: Decimal | None = None, volume_ml: int | None = None, cup_grams: Decimal | None = None,
    geometry_ml: int | None = None, heaped: bool = False, cut_grams: Decimal | None = None,
) -> tuple[Decimal, Literal["advisory", "impact", "conflict"] | None]:
    """Decide from a validated serving. Explicit model review takes precedence in the graph.

    For whole units the nutrition provider's kcal belong to the counted grams.
    For all other foods they belong to the visual grams. No user-entered weights here.
    """
    reliable = reliable_visual_portion(identity, confidence)
    if count is None and reliable and any(v is not None for v in (strip_grams, volume_ml, geometry_ml, cut_grams)):
        # Never downgrade a mandatory check just because a second cue reduces kcal.
        before = high_impact_portion(grams, kcal, confidence)
        if cut_grams is not None:
            if any(v is not None for v in (strip_grams, volume_ml, geometry_ml)):
                raise ValueError("solid cuts cannot also use strip or cup weights")
            adjusted, advise = _check_cuts(grams, kcal, cut_grams)
        else:
            adjusted, advise = _check_measure(
                grams, kcal, strip_grams=strip_grams, volume_ml=volume_ml, cup_grams=cup_grams, geometry_ml=geometry_ml,
                food_name=food_name,
            )
            # The visible footprint of a stack can miss lower layers. Don't
            # shrink a total by that projection, or infer an extra layer from it.
            if heaped and adjusted < grams:
                adjusted = grams
        adjusted_kcal = kcal * adjusted / grams
        after = high_impact_portion(adjusted, adjusted_kcal, confidence)
        if (before and kcal >= 300) or (after and adjusted_kcal >= 300):
            return adjusted, "impact"
        return adjusted, "advisory" if before or after or advise else None
    if count is not None and visual_grams is not None:
        if not 2 <= count <= 2000 or not 0 <= hidden_count <= count // 2 or count - hidden_count < 2:
            raise ValueError("invalid unit count")
        merged, conflict = reconcile_count(visual_grams, grams)
        low, high = sorted((visual_grams, grams))
        # A count alone does not tell us whether the units are slices or whole
        # items. A model expanding each into a full-size serving is unreliable
        # without independent visual evidence of intact units.
        if (reliable and not whole_units and grams >= 300 and grams >= 50 * count
                and grams >= 2 * visual_grams):
            return visual_grams, "advisory"

        small_units = count - hidden_count >= 12 and grams <= 5 * count
        # Compare the visible portion before including covered pieces. Never
        # multiply the returned nutrition by the number of layers a second time.
        visible = grams * (count - hidden_count) / count
        visible_delta = abs(visible - visual_grams)
        # A dozen or more small, dense units have a better scale cue than
        # the footprint of a pile. Bound both visible disagreement and total.
        delta = high - low
        if (reliable and small_units and kcal >= 4 * grams
                and max(visible, visual_grams) <= 2 * min(visible, visual_grams)
                and visible_delta * kcal <= 300 * grams and high <= Decimal("2.5") * low):
            checked = _check_kernel_mass(food_name, count, grams, kcal)
            proposed = _check_pile(checked, visual_grams, _cup_mass(geometry_ml, cup_grams), grams, kcal)
            if not heaped or proposed > checked:
                checked = proposed
            return checked, "advisory" if conflict or kcal >= 120 or checked != grams else None
        if reliable and grams <= 5 * count and kcal < 4 * grams:
            # When both estimates agree, counting a few small, uniform pieces
            # avoids rounding the mass of a small side twice.
            if count - hidden_count >= 3 and not conflict:
                return grams, None
            # Each partially visible unit was counted once. For a low-impact
            # layered handful use both cues instead of losing the lower layer.
            if (small_units and hidden_count and high <= 2 * low and high <= 100
                    and delta * kcal <= 60 * grams):
                # An overestimated unit size can exaggerate both the visible and
                # the hidden layer. If a separate cup check also puts the mass
                # on the visual side, take the median rather than adding layers.
                reference = _cup_mass(geometry_ml, cup_grams)
                if (reference is not None and max(reference, visual_grams) <= 2 * min(reference, visual_grams)
                        and min(grams, reference) <= visual_grams <= max(grams, reference)):
                    return visual_grams, "advisory"
                return _mass_midpoint(visual_grams, grams), "advisory"
        if conflict:
            # A handful of small low-energy items can have a large ratio but
            # little absolute error. Keep both mass and energy bounded.
            if (reliable and small_units and high <= 100 and high <= 4 * low
                    and high * kcal <= 60 * grams):
                return visual_grams, "advisory"
            # Keep the visual estimate for a bounded discrepancy. Check both
            # absolute mass and the change in calories at the same density.
            if reliable and high <= Decimal("2.5") * low and delta <= 100 and delta * kcal <= 60 * grams:
                return visual_grams, "advisory"
            return visual_grams, "conflict"
        kcal = kcal * merged / grams
        grams = merged
    if high_impact_portion(grams, kcal, confidence, corroborated=count is not None):
        if reliable and kcal < 300:
            return grams, "advisory"
        return grams, "impact"
    return grams, None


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
    if not original.is_finite() or not grams.is_finite() or not 0 < original <= 2000 or not 0 < grams <= 2000:
        raise ValueError("invalid snapshot weight")
    return {key: (Decimal(snapshot[key]) * grams / original).quantize(Decimal("0.1"))
            for key in METRICS}


def resize_estimate(snapshot: dict[str, str], grams: Decimal) -> dict[str, Decimal]:
    """Check both the original AI portion and the result, even after checkpoint recovery."""
    if (not isinstance(snapshot, dict) or set(snapshot) != {"grams", *METRICS}
            or not all(isinstance(value, str) for value in snapshot.values())):
        raise ValueError("incomplete serving snapshot")
    try:
        original = {key: Decimal(snapshot[key]) for key in METRICS}
        if validate_serving(original, Decimal(snapshot["grams"])) != original:
            raise ValueError("unrounded serving snapshot")
        return validate_serving(resize(snapshot, grams), grams)
    except DecimalException as error:
        raise ValueError("invalid serving snapshot") from error
