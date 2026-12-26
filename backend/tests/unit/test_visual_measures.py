"""Bound count-based household measures without using any plate labels or nutrient table."""

from decimal import Decimal as D

import pytest
from pydantic import ValidationError

from app.agent.state import StateMealItem
from app.nutrition.estimates import (
    assess_visual_portion, footprint_volume, minor_count_dispute, small_meal_impact,
)
from app.nutrition.household import cooked_cut_grams, cooked_strip_grams, kernel_weight_range
from app.providers.reasoning.dto import FoodEstimateDTO


@pytest.mark.parametrize(("food", "method"), [
    ("香肠", "煎熟切段"), ("鸡肉香肠", "烤"), ("烤肠", "厚切"),
    ("chicken sausages", "grilled, sliced into rounds"), ("sausage", "pan-fried"),
])
def test_cooked_rounds_use_diameter_and_length_of_visible_segments_only(food, method):
    assert cooked_cut_grams(food, method, 12, 25, 20) == D("94.2")
    for dims in [(2, 25, 20), (100, 25, 20), (5, 25, 9), (5, 25, 11), (8, 50, 25),
                 (5, 20, 45), (50, 40, 50)]:
        assert cooked_cut_grams(food, method, *dims) is None


@pytest.mark.parametrize(("food", "method"), [
    ("香肠", None), ("香肠炒饭", "熟"), ("半根香肠", "煎"), ("蔬菜", "切段"),
    ("raw sausage", "sliced"), ("sausage", "breaded and fried"), ("pork", "grilled"),
    ("sausages", "whole cooked"), ("grilled sausage", "sliced thinly"), ("sausage pizza", "baked"),
])
def test_thick_rounds_are_not_a_default_serving_or_a_fuzzy_food_match(food, method):
    assert cooked_cut_grams(food, method, 12, 25, 20) is None


@pytest.mark.parametrize("extras", [
    {"visual_geometry_ml": 50}, {"visual_volume_ml": 40}, {"visual_strip_grams": 50},
    {"visual_count": 8}, {"input_version": "v1"}, {"grams": None}, {"is_estimated": False},
    {"visual_heaped": 1}, {"visual_cut_grams": 2001},
])
def test_checkpoint_rejects_crossed_solid_and_bulk_measures(extras):
    with pytest.raises(ValidationError):
        StateMealItem.model_validate({
            "item_id": "a", "normalized_name": "熟香肠", "input_version": "vision.v1",
            "is_estimated": True, "grams": 90, "visual_cut_grams": 120, **extras,
        })


def test_heaps_do_not_lose_layers_to_a_smaller_cup_or_get_a_second_hidden_layer():
    args = dict(identity=D(".96"), confidence=D(".90"), volume_ml=125, cup_grams=D("200"))
    assert assess_visual_portion(D(144), D(120), **args) == (120, None)
    assert assess_visual_portion(D(144), D(120), **args, heaped=True)[0] == 144
    assert assess_visual_portion(D(81), D(120), **args, heaped=True)[0] == 90
    assert assess_visual_portion(D(144), D(120), identity=D(".96"), confidence=D(".9"), heaped=True) == (144, None)
    pile = dict(identity=D(".96"), confidence=D(".9"), count=32, hidden_count=8,
                visual_grams=D("25"), geometry_ml=40, cup_grams=D(150))
    assert assess_visual_portion(D(36), D(200), **pile)[0] == D("30.0")
    assert assess_visual_portion(D(36), D(200), **pile, heaped=True) == (36, "advisory")


def test_solid_chunk_estimate_is_bounded_and_never_clears_high_impact():
    args = dict(identity=D(".96"), confidence=D(".9"), cut_grams=D(100))
    mass, note = assess_visual_portion(D(40), D(110), **args)
    assert D(60) < mass < D(80) and note == "advisory"
    assert assess_visual_portion(D(110), D(220), **args)[0] == 110
    assert assess_visual_portion(D(12), D(40), **args)[0] == 12
    assert assess_visual_portion(D(75), D(300), **args)[1] == "impact"
    assert assess_visual_portion(D(60), D(250), **args)[1] == "impact"
    assert assess_visual_portion(D(40), D(240), **args) == (D("56.6"), "impact")
    with pytest.raises(ValueError, match="solid cuts"):
        assess_visual_portion(D(40), D(110), **args, volume_ml=20)
    assert assess_visual_portion(D(40), D(110), **{**args, "confidence": D(".79")}) == (40, None)
    assert assess_visual_portion(D(40), D(110), **{**args, "identity": D(".89")}) == (40, None)


@pytest.mark.parametrize(("food", "count"), [
    ("raw, whole almonds", 23), ("原味扁桃仁", 23), ("巴旦木", 23), ("花生仁", 28),
    ("Pistachio kernels", 49), ("去壳开心果", 49), ("shelled hazelnuts", 21),
    ("cashews", 17), ("夏威夷果仁", 11),
])
def test_plain_kernel_reference_includes_one_ounce(food, count):
    lo, hi = kernel_weight_range(food, count)
    assert lo <= D("28.35") <= hi
    lo2, hi2 = kernel_weight_range(food, 2 * count)
    assert lo2 == lo * 2 and hi2 == hi * 2


@pytest.mark.parametrize("food", [
    "peanuts in shell", "带壳花生", "花生", "花生米拌黄瓜", "杏仁奶", "巴旦木碎",
    "almond butter", "sliced almonds", "large almonds", "chocolate almonds", "mixed nuts",
    "raw almond milk", "candied cashews", "walnut halves", "almond or peanut", "peanut pods",
])
def test_an_ambiguous_name_never_supplies_a_unit_mass(food):
    assert kernel_weight_range(food, 25) is None


def test_plain_units_have_limited_influence_and_cannot_override_a_missing_or_uncertain_portion():
    args = dict(confidence=D("0.9"), identity=D("0.95"), count=42, visual_grams=D(45))
    for name in ("榛仁", "whole hazelnuts"):
        grams, note = assess_visual_portion(D(42), D(252), food_name=name, **args)
        assert grams == D("48.8") and note == "advisory"
    # Leave an unrecognized form and a very different unit size alone.
    assert assess_visual_portion(D(42), D(252), food_name="榛子酱", **args) == (42, "advisory")
    assert assess_visual_portion(D(42), D(252), food_name="开心果仁", **args) == (42, "advisory")
    assert assess_visual_portion(D(45), D(270), food_name="榛仁", identity=D(".95"),
                                 confidence=D(".9")) == (45, "advisory")
    assert assess_visual_portion(D(42), D(252), food_name="榛仁", **{**args, "confidence": D(".5")}) == (
        D("43.5"), "impact",
    )
    assert assess_visual_portion(D(168), D(1008), food_name="榛仁",
                                 **{**args, "count": 168, "visual_grams": D(170)}) == (168, "advisory")


def test_small_unit_handling_respects_confidence_energy_and_evidence_of_an_extra_layer():
    args = dict(confidence=D("0.9"), identity=D("0.96"), count=20, visual_grams=D(50))
    assert assess_visual_portion(D(90), D(63), **args) == (50, "advisory")
    assert assess_visual_portion(D(90), D(63), hidden_count=3, **args) == (D("67.1"), "advisory")
    assert assess_visual_portion(D(90), D(200), hidden_count=3, **args) == (50, "conflict")
    assert assess_visual_portion(D(15), D(10), **{**args, "count": 5, "visual_grams": D(13)}) == (15, None)
    assert assess_visual_portion(D(15), D(10), **{**args, "count": 5, "visual_grams": D(13),
                                                  "confidence": None}) == (D("14.0"), None)


@pytest.mark.parametrize(("count", "hidden"), [(None, 1), (2, 1), (4, 3), (10, 11)])
def test_checkpoint_rejects_a_hidden_majority_or_orphaned_count(count, hidden):
    with pytest.raises(ValidationError):
        StateMealItem(item_id="example", normalized_name="小食", input_version="vision.v1",
                      visual_count=count, visual_hidden_count=hidden)


@pytest.mark.parametrize(("name", "amount"), [
    ("pan-fried bacon strips", "24"), ("crispy, fried strips bacon", "24"),
    ("香煎培根片", "24"), ("cooked turkey bacon", "24.3"), ("烤火鸡培根", "24.3"),
])
def test_cooked_strip_is_a_weight_reference_for_complete_slices_only(name, amount):
    assert cooked_strip_grams(name, 3) == D(amount)
    assert cooked_strip_grams(name, 0) is None
    assert cooked_strip_grams(name, 2000) is None


@pytest.mark.parametrize("name", [
    "raw bacon", "bacon", "thick cut bacon", "back bacon grilled", "炒培根碎", "烤厚切培根",
    "turkey bacon bits", "fried bacon crumbles", "bacon wrapped asparagus", "cooked bacon and eggs",
    "extra crispy half strips bacon", "fried tofu strips", "烤培根卷", "煎培根沙拉", "烤培根味薯片",
])
def test_other_forms_do_not_use_a_regular_bacon_slice(name):
    assert cooked_strip_grams(name, 3) is None


def test_volume_is_advisory_bounded_and_does_not_replace_a_confident_whole_count():
    args = dict(identity=D(".95"), confidence=D(".85"), volume_ml=125, cup_grams=D("200"))
    assert assess_visual_portion(D(144), D(100), **args) == (120, None)
    assert assess_visual_portion(D(196), D(180), **args) == (140, "advisory")
    # Reject an incompatible volume, an excessive change in calories, or too much mass.
    assert assess_visual_portion(D(201), D(100), **args) == (201, "advisory")
    assert assess_visual_portion(D(196), D(400), **args) == (196, "advisory")
    assert assess_visual_portion(D(625), D(250), **{**args, "volume_ml": 500}) == (625, "advisory")
    for cup in (None, D(5), D("376"), D("NaN")):
        assert assess_visual_portion(D(144), D(100), **{**args, "cup_grams": cup}) == (144, None)
    assert assess_visual_portion(D(144), D(100), **{**args, "identity": D(".89")}) == (144, None)
    assert assess_visual_portion(D(144), D(100), **{**args, "confidence": D(".59")}) == (144, "impact")
    assert assess_visual_portion(D(144), D(100), count=2, visual_grams=D(144), **args) == (144, None)


def test_reference_weights_never_downgrade_a_mandatory_high_energy_check():
    args = dict(identity=D(".95"), confidence=D(".90"))
    assert assess_visual_portion(D(60), D(300), strip_grams=D(48), **args) == (48, "impact")
    assert assess_visual_portion(D(40), D(200), strip_grams=D(32), **args) == (32, "advisory")
    assert assess_visual_portion(D(40), D(200), strip_grams=D(8), **args) == (40, "advisory")
    assert assess_visual_portion(D(60), D(300), volume_ml=50, cup_grams=D(200), **args)[1] == "impact"
    assert assess_visual_portion(D(50), D(250), volume_ml=90, cup_grams=D(200), **args) == (60, "impact")


@pytest.mark.parametrize("invalid", [0, -1, "NaN", "Infinity", True, 2001, "1.234"])
def test_invalid_reference_cup_is_rejected_at_provider_boundary(invalid):
    with pytest.raises(ValidationError):
        FoodEstimateDTO(item_id="id", nutrition=None, cup_grams=invalid)


@pytest.mark.parametrize("extras", [
    {"visual_count": 4}, {"visual_strip_grams": "20"}, {"input_version": "v1"}, {"is_estimated": False},
    {"grams": None}, {"visual_volume_ml": 4001}, {"visual_volume_ml": True},
])
def test_checkpoint_does_not_mix_visual_measures_with_text_or_another_unit(extras):
    with pytest.raises(ValidationError):
        StateMealItem.model_validate({
            "item_id": "one", "normalized_name": "蔬菜", "input_version": "vision.v1",
            "is_estimated": True, "grams": 90, "visual_volume_ml": 120, **extras,
        })


def test_footprint_and_scooped_volume_do_not_get_two_votes():
    assert footprint_volume(50, 25) == 125 and footprint_volume(5, 11) == 6
    assert footprint_volume(1, 1) is None and footprint_volume(500, 120) is None
    args = dict(identity=D(".95"), confidence=D(".85"), geometry_ml=100, cup_grams=D(250))
    assert assess_visual_portion(D(144), D(100), **args) == (120, None)
    assert assess_visual_portion(D(144), D(100), volume_ml=100, **args) == (120, None)
    # Two conflicting descriptions of the same mound should leave its mass alone.
    assert assess_visual_portion(D(144), D(100), volume_ml=151, **args) == (144, "advisory")
    assert assess_visual_portion(D(144), D(100), **{**args, "confidence": D(".79")}) == (144, None)
    assert assess_visual_portion(D(144), D(100), **{**args, "cup_grams": None}) == (144, None)


def test_large_disagreement_needs_consistent_volumes_and_a_bounded_change():
    args = dict(identity=D(".95"), confidence=D(".85"), volume_ml=50, cup_grams=D(250))
    assert assess_visual_portion(D(135), D(160), **args) == (135, "advisory")
    assert assess_visual_portion(D(135), D(160), geometry_ml=50, **args) == (D("96.9"), "advisory")
    assert assess_visual_portion(D(151), D(160), geometry_ml=50, **args) == (151, "advisory")
    assert assess_visual_portion(D(135), D(400), geometry_ml=50, **args) == (135, "advisory")
    assert assess_visual_portion(D(135), D(600), geometry_ml=50, **args) == (135, "impact")
    args.update(geometry_ml=135, volume_ml=135)
    assert assess_visual_portion(D(50), D(160), **args) == (D("69.6"), "advisory")
    assert assess_visual_portion(D(400), D(160), **args) == (400, "advisory")


def test_pile_adjustment_requires_two_signals_in_the_same_direction_and_respects_large_conflicts():
    args = dict(identity=D(".95"), confidence=D(".85"), count=30, visual_grams=D(45), cup_grams=D(90))
    assert assess_visual_portion(D(30), D(180), geometry_ml=125, **args) == (D("36.7"), "advisory")
    for volume in (None, 80, 400):
        assert assess_visual_portion(D(30), D(180), geometry_ml=volume, **args) == (30, "advisory")
    assert assess_visual_portion(D(20), D(120), geometry_ml=125, **args) == (45, "conflict")
    args.update(visual_grams=D(100), cup_grams=D(200))
    assert assess_visual_portion(D(60), D(360), geometry_ml=125, **args) == (60, "advisory")


@pytest.mark.parametrize("extras", [
    {"visual_count": 11}, {"visual_count": 16, "visual_hidden_count": 5},
    {"visual_count": 12, "grams": 65}, {"visual_strip_grams": "20"}, {"input_version": "v1"},
    {"is_estimated": False}, {"grams": None}, {"visual_geometry_ml": 4}, {"visual_geometry_ml": True},
])
def test_checkpoint_geometry_requires_a_valid_bulk_or_small_pile(extras):
    with pytest.raises(ValidationError):
        StateMealItem.model_validate({
            "item_id": "one", "normalized_name": "蔬菜", "input_version": "vision.v1",
            "is_estimated": True, "grams": 50, "visual_geometry_ml": 120, **extras,
        })


def test_tiny_count_disputes_are_bounded_by_both_servings_and_the_whole_meal():
    assert minor_count_dispute(4, D(2), D(1), D(10), D(5)) == (8, 4)
    for count, weight, energy in [(1, 4, 4), (2, 11, 10), (10, 21, 9), (4, 15, 16), (4, 5, 13), (4, 2, 0)]:
        assert minor_count_dispute(count, D(weight), D(energy), D(2), D(2)) is None
        assert minor_count_dispute(count, D(2), D(2), D(weight), D(energy)) is None
    sides = [(D(6), D(5))] * 2
    main = [(D(120), D(100))]
    assert small_meal_impact(sides, main)
    assert not small_meal_impact(sides, [])
    assert not small_meal_impact(sides, [(D(119), D(100))])
    assert not small_meal_impact(sides, [(D(120), D(99))])
    assert not small_meal_impact(sides + [(D(".1"), D(0))], main * 10)
    assert not small_meal_impact(sides + [(D(0), D(".1"))], main * 10)


def test_small_covered_units_need_a_consistent_independent_cup_size_before_preferring_the_median():
    args = dict(identity=D(".95"), confidence=D(".9"), count=24, hidden_count=4,
                visual_grams=D(40), cup_grams=D(150))
    assert assess_visual_portion(D(70), D(42), geometry_ml=60, **args) == (40, "advisory")
    for volume in [None, 5, 100]:
        assert assess_visual_portion(D(70), D(42), geometry_ml=volume, **args) == (D("52.9"), "advisory")
    # A large high-energy conflict stays mandatory.
    assert assess_visual_portion(D(110), D(660), geometry_ml=60, **args) == (40, "conflict")


def test_independent_bulk_reference_can_veto_only_an_unsupported_decrease():
    # A 100 mL portion described as 85 g. A light cup would shrink it,
    # but a denser reference also compatible with the food supports 85 g.
    args = dict(identity=D(".97"), confidence=D(".82"), volume_ml=100, geometry_ml=100, cup_grams=D("140"))
    assert assess_visual_portion(D(85), D(140), **args, food_name="scrambled eggs") == (85, "advisory")
    assert assess_visual_portion(D(85), D(140), **args, food_name="炒鸡蛋") == (85, "advisory")
    assert assess_visual_portion(D(110), D(175), **args, food_name="grilled diced chicken breast") == (110, "advisory")
    assert assess_visual_portion(D(110), D(175), **args, food_name="熟鸡胸肉丁") == (110, "advisory")
    for other in ("scrambled egg whites", "炒鸡蛋饭", "chicken breast", "raw cubed chicken breast",
                  "fried chicken breast salad", "炸鸡胸肉丁", "番茄炒蛋", "egg omelette"):
        assert assess_visual_portion(D(85), D(140), **args, food_name=other) == assess_visual_portion(
            D(85), D(140), **args,
        )
    for change in ({"volume_ml": None}, {"geometry_ml": None}, {"cup_grams": None},
                   {"cup_grams": D(180)}, {"volume_ml": 220}, {"confidence": D(".79")}):
        options = {**args, **change}
        assert assess_visual_portion(D(85), D(140), **options, food_name="scrambled eggs") == assess_visual_portion(
            D(85), D(140), **options,
        )
    # No invented weights when even the alternative is lower. No increase
    # beyond the usual check when the measured volume supports a higher mass.
    for weight in (105, 40):
        assert assess_visual_portion(D(weight), D(130), **args, food_name="scrambled eggs") == assess_visual_portion(
            D(weight), D(130), **args,
        )
    assert assess_visual_portion(D(85), D(350), **args, food_name="scrambled eggs") == (85, "impact")
