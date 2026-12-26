"""Approximate household weights for unambiguous units. No nutrient values."""

import re
from decimal import Decimal


# UT MD Anderson, "What is the healthiest type of nut?", units per ounce.
# https://www.mdanderson.org/cancerwise/nuts-101--how-to-work-these-nutritional-powerhouses-into-your-diet.h00-159775656.html
# Use a range when the table gives one. Exclude halves and multi-kernel pods.
_PER_OUNCE = (
    (re.compile(r"almonds?|巴旦木仁?|扁桃仁"), 23, 23),
    (re.compile(r"hazelnuts?|榛子仁|榛仁"), 21, 21),
    (re.compile(r"cashews?|腰果仁?"), 16, 18),
    (re.compile(r"macadamia nuts?|夏威夷果仁|澳洲坚果仁"), 10, 12),
    (re.compile(r"pistachio kernels?|开心果仁|去壳开心果"), 49, 49),
    (re.compile(r"peanut kernels?|花生仁"), 28, 28),
)
_PLAIN = re.compile(r"^(?:(?:raw|whole|plain|unsalted|shelled)[, ]+|原味|生的?|整颗)+")


def kernel_weight_range(name: str, count: int) -> tuple[Decimal, Decimal] | None:
    """Return a household measure only for an unambiguous complete name."""
    food = _PLAIN.sub("", name.strip().casefold())
    for pattern, minimum, maximum in _PER_OUNCE:
        if pattern.fullmatch(food):
            total = Decimal("28.35") * count
            return total / maximum, total / minimum
    return None


# Health Canada, Nutrient Value of Some Common Foods, table 9: 3 cooked
# regular bacon slices weigh about 24 g. CNF 5462: cooked turkey, 8.1 g.
# Back bacon, thick cuts, pieces and mixed dishes are different measures.
_BACON = re.compile(
    r"(?:(?:regular|thin|whole|crispy|cooked|pan fried|fried|baked|broiled|roasted|"
    r"strips?|slices?|sliced|pork|turkey) )*bacon"
    r"(?: (?:strips?|slices?|sliced|crispy|cooked|pan fried|fried|baked|broiled|roasted))*"
)
_COOKED = re.compile(r"\b(?:crispy|cooked|fried|baked|broiled|roasted)\b")
_BACON_ZH = re.compile(r"(?:香煎|煎熟|煎|烤熟|烤|熟|煎脆|烤脆)(?:薄片|整条)?(?:火鸡肉?|猪肉)?培根(?:薄片|片|条)?")


def cooked_strip_grams(name: str, count: int) -> Decimal | None:
    """Only apply a cooked slice measure to a matching, explicitly cooked food."""
    if not 1 <= count <= 200:
        return None
    food = re.sub(r"[, -]+", " ", name.strip().casefold())
    if not ((_BACON.fullmatch(food) and _COOKED.search(food)) or _BACON_ZH.fullmatch(food)):
        return None
    return count * Decimal("8.1" if "turkey" in food or "火鸡" in food else "8")


# AUSNUT 2023, Food measures 45520, 45532, 45548, 45554, 45557.
# https://www.foodstandards.gov.au/science-data/food-nutrient-databases/ausnut/data-files
# A rough reference for ordinary cooked sausage. No nutrition or serving defaults.
_LINK_WORDS = frozenset(
    "sausage sausages link links chicken beef pork lamb turkey breakfast italian smoked "
    "regular thick short small medium large round rounds pieces cuts cut sliced slices "
    "segments chunks cylinders sections into pan grilled roasted cooked fried baked boiled steamed".split()
)
_LINK_COOKING = frozenset("grilled roasted cooked fried baked boiled steamed".split())
_LINK_ZH = re.compile(
    r"(?:香煎|煎熟|烤熟|煮熟|煎|烤|蒸|煮|熟|切成|切段|切块|切片|厚切|厚片|圆段|小段|粗|段|片|"
    r"鸡肉|牛肉|猪肉|羊肉|火鸡肉|早餐|德式|香肠|肉肠|烤肠|[\s，、,])+"
)


def cooked_cut_grams(food: str, preparation: str | None, count: int, diameter_mm: int, length_mm: int) -> Decimal | None:
    """Use the solid volume of visible thick rounds, never inferred hidden pieces or a loose cup."""
    if (not 3 <= count <= 60 or not 12 <= diameter_mm <= 40 or not 10 <= length_mm <= 50
            or 2 * length_mm < diameter_mm or length_mm > 2 * diameter_mm):
        return None
    name = f"{food} {preparation or ''}".strip().casefold()
    words = set(re.split(r"[\s,()-]+", name)) - {""}
    english = (words <= _LINK_WORDS and bool(words & {"sausage", "sausages"})
               and bool(words & _LINK_COOKING))
    if not english and not (
        _LINK_ZH.fullmatch(name) and re.search(r"香肠|肉肠|烤肠", name) and re.search(r"[煎烤蒸煮熟]", name)
    ):
        return None
    # pi * (d/2)^2 * length in mm³, divided by 1,000 for mL.
    volume = Decimal("3.141593") * diameter_mm**2 * length_mm * count / 4000
    mass = (volume * Decimal("0.8")).quantize(Decimal("0.1"))
    return mass if 0 < mass <= 2000 else None


# AUSNUT 2023 Food measures, 44656–44661 and 45136/45141.
# Packing varies. Only use these g/mL references to detect disagreement
# with a reported cup weight, never to supply a portion or nutrients.
_SCRAMBLED = re.compile(r"(?:plain )?scrambled eggs?|(?:清|嫩)?炒(?:鸡)?蛋")
_DICED_BREAST = re.compile(
    r"(?:(?:cooked|baked|roasted|grilled) (?:cubed|chopped|diced)|"
    r"(?:cubed|chopped|diced) (?:cooked|baked|roasted|grilled)) chicken breasts?|"
    r"(?:烤熟?|熟|煎熟)(?:切丁)?鸡胸(?:肉)?(?:丁|块)|(?:烤熟?|熟|煎熟)切丁鸡胸(?:肉)?"
)


def bulk_density_reference(name: str) -> Decimal | None:
    """Restrict the comparison to the named cooked forms. Exclude mixed dishes."""
    food = re.sub(r"[, -]+", " ", name.strip().casefold())
    if _SCRAMBLED.fullmatch(food):
        return Decimal("0.89")
    if _DICED_BREAST.fullmatch(food):
        return Decimal("1.2")
    return None
