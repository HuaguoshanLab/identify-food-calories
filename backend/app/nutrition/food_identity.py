"""Deterministic identity constraints, independent of similarity and evaluation labels."""

from __future__ import annotations

import re
from functools import lru_cache

from app.nutrition.schemas import FoodRelation, QualifiedFood

FOOD_IDENTITY_POLICY_VERSION = "food-identity-qualifiers.v2"

# These are recognizable identity discriminators, not a universal food classifier.
# Unknown queries keep the existing retrieval policy. Known subtype conflicts
# are vetoed; dish, cut and preparation requirements need catalog evidence.
_PATTERNS: dict[str, dict[str, str]] = {
    "base_food": {
        "tofu": r"豆腐|豆花|(?<![a-z])(?:tofu|(?:soy[ -]?)?bean[ -]+curd)(?![a-z])",
        "potato": r"土豆(?!粉)|马铃薯|(?<![a-z])potato(?:es)?(?![a-z]|[ -]+(?:starch[ -]+)?noodles?)",
        "beans": r"(?:黄|黑|红|绿|白|芸|蚕|豌|扁|大)豆(?!腐|浆|奶)|鹰嘴豆|(?<![a-z])(?:beans?|lentils?|chickpeas?)(?![a-z]|[ -]+curd)",
        "rice": r"米饭|白饭|糙米|炒饭|拌饭|焖饭|盖饭|烩饭|煲仔饭|(?<![a-z])rice(?![a-z]|[ -]+(?:noodles?|vermicelli))",
        "noodles": r"面条|挂面|意面|炒面|拌面|焖面|土豆粉|米粉|(?<![a-z])(?:noodles?|pasta|vermicelli)(?![a-z])",
        "egg": r"鸡蛋|鸭蛋|炒蛋|煮蛋|蒸蛋|蛋羹|蛋炒|蛋包|(?<![a-z])eggs?(?![a-z])",
        "milk": r"牛奶|羊奶|豆奶|豆浆|(?<![a-z])milk(?![a-z])",
        "yogurt": r"酸奶|(?<![a-z])yogh?urt(?![a-z])",
        "chicken": r"鸡(?!蛋)|(?<![a-z])chicken(?![a-z])",
        "beef": r"牛肉|牛腩|牛排|牛腱|(?<![a-z])beef(?![a-z])",
        "pork": r"猪肉|猪排|猪蹄|五花肉|(?<![a-z])pork(?![a-z])",
        "duck": r"鸭(?!蛋)|(?<![a-z])duck(?![a-z])",
        "fish": r"鱼|(?<![a-z])(?:fish|salmon|tuna|cod)(?![a-z])",
        "bun": r"包子|生煎包|(?<![a-z])buns?(?![a-z])",
    },
    "species": {
        "chicken": r"鸡(?!蛋)|(?<![a-z])chicken(?![a-z])",
        "beef": r"牛肉|牛腩|牛排|牛腱|(?<![a-z])beef(?![a-z])",
        "pork": r"猪肉|猪排|猪蹄|五花肉|(?<![a-z])pork(?![a-z])",
        "duck": r"鸭|(?<![a-z])duck(?![a-z])",
    },
    "cut": {
        "wing": r"鸡翅|鸭翅|翅根|翅中|翅尖|(?<![a-z])wings?(?![a-z])",
        "breast": r"胸肉|胸脯|鸡胸|鸭胸|(?<![a-z])breasts?(?![a-z])",
        "leg": r"鸡腿|鸭腿|腿肉|(?<![a-z])(?:thighs?|drumsticks?|legs?)(?![a-z])",
    },
    "tofu_kind": {
        "soft": r"(?:嫩|软|绢|内酯|南)豆腐|(?<![a-z])(?:soft|silken)[ -]+tofu(?![a-z])",
        "firm": r"(?:老|硬|北)豆腐|(?<![a-z])(?:extra[ -]+)?firm[ -]+tofu(?![a-z])",
    },
    "dish": {
        "rice_dish": r"炒饭|拌饭|焖饭|盖饭|烩饭|煲仔饭|(?<![a-z])(?:fried|mixed|pilaf)[ -]+rice(?![a-z])|(?<![a-z])risotto(?![a-z])",
        "noodle_dish": r"炒面|拌面|焖面|(?<![a-z])(?:fried|mixed)[ -]+noodles?(?![a-z])",
    },
    "preparation": {
        "deep_fried": r"炸|(?<![a-z])deep[ -]fried(?![a-z])",
        "pan_fried": r"煎|(?<![a-z])pan[ -](?:fried|seared)(?![a-z])",
        "stir_fried": r"炒|(?<![a-z])stir[ -]fried(?![a-z])",
        "boiled": r"煮|(?<![a-z])(?:hard[ -])?boiled(?![a-z])",
        "steamed": r"蒸|(?<![a-z])steamed(?![a-z])",
        "roasted": r"烤|(?<![a-z])(?:roasted|baked|grilled)(?![a-z])",
    },
}
_FRYING = frozenset({"deep_fried", "pan_fried", "stir_fried"})
_GENERIC_FRIED = re.compile(r"(?<![a-z])fried(?![a-z])")


@lru_cache(maxsize=512)
def _features(text: str) -> dict[str, frozenset[str]]:
    normalized = text.casefold()
    values = {
        dimension: frozenset(
            value
            for value, pattern in options.items()
            if re.search(pattern, normalized)
        )
        for dimension, options in _PATTERNS.items()
    }
    if _GENERIC_FRIED.search(normalized) and not values["preparation"] & _FRYING:
        # English "fried rice" does not distinguish deep/pan/stir frying.
        values["preparation"] |= _FRYING
    return values


def matches_food_identity(
    query: str,
    food: QualifiedFood,
    *,
    relation: FoodRelation = FoodRelation.SAME_CLASS,
) -> bool:
    requirements = _features(query)
    # Canonical names, controlled aliases and preparation are catalog authority;
    # never use query substrings or similarity to manufacture missing qualifiers.
    profiles = [
        _features(name)
        for name in (food.canonical_name, *food.aliases, food.prepared_state)
    ]
    for dimension, required in requirements.items():
        if not required:
            continue
        available = frozenset().union(*(profile[dimension] for profile in profiles))
        if dimension == "base_food":
            # Category evidence belongs to the food identity, never its method
            # field or an embedding/relation label. Unknown canonical names may
            # use controlled aliases, but aliases cannot erase a known conflict.
            canonical = profiles[0][dimension]
            if canonical and canonical != required:
                return False
            name_categories = [p[dimension] for p in profiles[:-1]]
            if not any(categories == required for categories in name_categories):
                return False
            continue
        if dimension in {"species", "cut", "tofu_kind"}:
            canonical = profiles[0][dimension]
            if canonical and not required <= canonical:
                # A contradictory alias cannot turn breast into wing or firm
                # tofu into silken tofu when the canonical identity is explicit.
                return False
        if (
            dimension == "preparation"
            and relation is FoodRelation.REGIONAL_PREPARATION_VARIANT
        ):
            # Curated preparation alternatives may differ in method, but never
            # override an explicit cut, tofu type, species or complete-dish constraint.
            continue
        if dimension == "tofu_kind" and not available:
            # An unspecified tofu type remains an ASK alternative under the
            # existing contract; it cannot become an automatic exact match.
            continue
        if (
            not required & available
            if dimension == "preparation"
            else not required <= available
        ):
            return False
    return True
