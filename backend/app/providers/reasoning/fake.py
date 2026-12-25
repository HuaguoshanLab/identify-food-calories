"""Deterministic reasoning-provider substitute for tests and local development."""

from __future__ import annotations
from app.core.logging import observed

from collections import deque
from dataclasses import dataclass
from decimal import Decimal

from app.providers.reasoning.dto import (
    FoodEstimatesDTO, MealSuggestionsDTO,
    ApplyCorrectionRequest,
    ApplyCorrectionResult,
    CorrectionDTO,
    ParseMealRequest,
    ParseMealResult,
    ParsedMealItemDTO,
    ParsedMealDTO,
    ProviderCallError,
    ProviderCallMetadataDTO,
    ProviderFailureKind,
    ProviderUsageDTO,
    WeeklyReviewOutputDTO,
    WeeklyReviewRequest,
    WeeklyReviewResult,
)


@dataclass(frozen=True, slots=True)
class FakeProviderCall:
    """Audit-friendly trace deliberately excluding request/response bodies."""

    operation: str
    call_id: str
    model_alias: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: Decimal
    latency_ms: int


ParseOutcome = ParseMealResult | ProviderCallError
CorrectionOutcome = ApplyCorrectionResult | ProviderCallError
WeeklyReviewOutcome = WeeklyReviewResult | ProviderCallError


class FakeReasoningModelProvider:
    """Script exact provider behaviour without opening a network connection."""

    def __init__(self) -> None:
        self._parse_outcomes: deque[ParseOutcome] = deque()
        self._correction_outcomes: deque[CorrectionOutcome] = deque()
        self._weekly_review_outcomes: deque[WeeklyReviewOutcome] = deque()
        self.calls: list[FakeProviderCall] = []

    def queue_parse_result(
        self,
        value: ParsedMealDTO,
        *,
        usage: ProviderUsageDTO | None = None,
        latency_ms: int = 0,
        model_alias: str = "fake-reasoning-v1",
    ) -> None:
        self._parse_outcomes.append(
            ParseMealResult(
                value=value,
                metadata=_metadata(
                    usage=usage, latency_ms=latency_ms, model_alias=model_alias
                ),
            )
        )

    def queue_correction_result(
        self,
        value: CorrectionDTO,
        *,
        usage: ProviderUsageDTO | None = None,
        latency_ms: int = 0,
        model_alias: str = "fake-reasoning-v1",
    ) -> None:
        self._correction_outcomes.append(
            ApplyCorrectionResult(
                value=value,
                metadata=_metadata(
                    usage=usage, latency_ms=latency_ms, model_alias=model_alias
                ),
            )
        )

    def queue_parse_error(
        self, *, kind: ProviderFailureKind, code: str, safe_message: str | None = None
    ) -> None:
        self._parse_outcomes.append(
            ProviderCallError(
                kind=kind,
                code=code,
                safe_message=safe_message or "Scripted parse provider failure.",
            )
        )

    def queue_correction_error(
        self, *, kind: ProviderFailureKind, code: str, safe_message: str | None = None
    ) -> None:
        self._correction_outcomes.append(
            ProviderCallError(
                kind=kind,
                code=code,
                safe_message=safe_message or "Scripted correction provider failure.",
            )
        )

    def queue_weekly_review_result(
        self,
        value: WeeklyReviewOutputDTO,
        *,
        usage: ProviderUsageDTO | None = None,
        latency_ms: int = 0,
        model_alias: str = "fake-reasoning-v1",
    ) -> None:
        self._weekly_review_outcomes.append(
            WeeklyReviewResult(
                value=value,
                metadata=_metadata(usage=usage, latency_ms=latency_ms, model_alias=model_alias),
            )
        )

    def queue_weekly_review_error(
        self, *, kind: ProviderFailureKind | str, code: str, safe_message: str | None = None
    ) -> None:
        normalized_kind = (
            ProviderFailureKind[kind] if isinstance(kind, str) and kind in ProviderFailureKind.__members__
            else ProviderFailureKind(kind)
        )
        self._weekly_review_outcomes.append(
            ProviderCallError(
                kind=normalized_kind,
                code=code,
                safe_message=safe_message or "Scripted weekly review provider failure.",
            )
        )

    @observed("provider")
    async def parse_meal(self, request: ParseMealRequest) -> ParseMealResult:
        del request  # Input can contain meal text; trace storage must not retain it.
        outcome = _next_parse_outcome(self._parse_outcomes)
        self._record_call("parse_meal", outcome)
        if isinstance(outcome, ProviderCallError):
            raise outcome
        return outcome

    async def apply_correction(
        self, request: ApplyCorrectionRequest
    ) -> ApplyCorrectionResult:
        del request  # See parse_meal: only safe metadata is retained.
        outcome = _next_correction_outcome(self._correction_outcomes)
        self._record_call("apply_correction", outcome)
        if isinstance(outcome, ProviderCallError):
            raise outcome
        return outcome

    async def generate_weekly_review(self, request: WeeklyReviewRequest) -> WeeklyReviewResult:
        del request  # Facts are sensitive health data; this trace intentionally retains no body.
        outcome = _next_weekly_review_outcome(self._weekly_review_outcomes)
        self._record_call("generate_weekly_review", outcome)
        if isinstance(outcome, ProviderCallError):
            raise outcome
        return outcome

    def _record_call(
        self, operation: str, outcome: ParseOutcome | CorrectionOutcome | WeeklyReviewOutcome
    ) -> None:
        metadata = outcome.metadata if not isinstance(outcome, ProviderCallError) else outcome.metadata
        metadata = metadata or _metadata()
        self.calls.append(
            FakeProviderCall(
                operation=operation,
                call_id=metadata.call_id,
                model_alias=metadata.model_alias,
                prompt_tokens=metadata.usage.prompt_tokens,
                completion_tokens=metadata.usage.completion_tokens,
                cost_usd=metadata.usage.cost_usd,
                latency_ms=metadata.latency_ms,
            )
        )


    async def estimate_foods(self, items: dict[str, dict[str, str]]) -> tuple[FoodEstimatesDTO, ProviderCallMetadataDTO]:
        # Synthetic responses only. These values are never used by the live provider.
        fixtures = {
            "鸡胸肉": ("165", "31", "3.6", "0"),
            "水煮蛋": ("155", "12.6", "10.6", "1.1"),
            "米饭": ("130", "2.69", "0.28", "28.17"),
        }
        portions = {("米饭", "半碗"): "75", ("水煮蛋", "一个"): "50"}
        estimates = []
        for key, food in items.items():
            estimated = portions.get((food["food"], food.get("portion", "")))
            grams = food.get("grams", estimated)
            nutrition = None if not grams or food["food"] == "火星菜" else {
                metric: (Decimal(value) * Decimal(grams) / 100).quantize(Decimal("0.1"))
                for metric, value in zip(("energy_kcal", "protein_g", "fat_g", "carbohydrate_g"),
                                         fixtures.get(food["food"], ("130", "2.7", "0.3", "28.2")), strict=True)
            }
            estimates.append({"item_id": key, "nutrition": nutrition, "estimated_grams": estimated})
        return FoodEstimatesDTO.model_validate({"items": estimates}), _metadata()

    async def suggest_meals(self, constraints: dict[str, object]) -> tuple[MealSuggestionsDTO, ProviderCallMetadataDTO]:
        # Fixed, intentionally bounded fixture exercises both target mismatch and acceptance.
        names = {"breakfast": ("鸡蛋燕麦粥", 400), "lunch": ("鸡肉蔬菜饭", 550),
                 "dinner": ("番茄牛肉面", 480), "snack": ("酸奶", 100)}
        previous = constraints.get("previous")
        if isinstance(previous, list) and any(meal["name"] == "鸡蛋燕麦粥" for meal in previous):
            names.update(breakfast=("全麦吐司配牛奶", 400), lunch=("香煎虾仁荞麦面", 550),
                         dinner=("菌菇豆腐配杂粮饭", 480))
        elif isinstance(previous, list) and any(meal["name"] == "全麦吐司配牛奶" for meal in previous):
            names.update(breakfast=("小米南瓜粥", 400), lunch=("牛肉土豆饭", 550),
                         dinner=("彩椒鸡丝卷", 480))
        elif isinstance(previous, list) and any(meal["name"] == "小米南瓜粥" for meal in previous):
            names.update(breakfast=("玉米配酸奶", 400), lunch=("香菇豆腐面", 550),
                         dinner=("西芹虾仁饭", 480))
        meals = []
        slots = constraints["slots"]
        if not isinstance(slots, list):
            raise ValueError("missing meal slots")
        target = constraints["target"]
        if not isinstance(target, dict):
            raise ValueError("missing target")
        for slot in slots:
            name, grams = names[slot]
            if Decimal(str(target["energy_kcal"]["upper"])) < 1700:
                grams = round(grams * 0.82)
            if constraints.get("replace"):
                name = str(constraints.get("food") or "") or ("清蒸鱼配米饭" if constraints["replace"] != "清蒸鱼配米饭" else "豆腐蔬菜饭")
            meals.append({"slot": slot, "name": name, "grams": grams,
                          "method": "蒸", "flavour": "清淡", "ingredients": [name],
                          "nutrition": {"energy_kcal": grams * Decimal("1.2"), "protein_g": grams * Decimal("0.06"),
                                        "fat_g": grams * Decimal("0.04"), "carbohydrate_g": grams * Decimal("0.15")}})
        return MealSuggestionsDTO.model_validate({"meals": meals}), _metadata()


class RiceOnlyFakeReasoningModelProvider(FakeReasoningModelProvider):
    """The meal analysis integration fake recognises the supported rice sentinels.

    Keeping this narrow prevents a test double from quietly becoming a second food parser or a
    source of nutrition facts.  Any other wording follows the normal scripted-failure path.
    """

    async def parse_meal(self, request: ParseMealRequest) -> ParseMealResult:
        normalized = " ".join(request.meal_description.casefold().split())
        if normalized in {"米饭", "米饭 100 克", "米饭100克", "cooked rice 100 g", "米饭 100 克，我不吃辣", "米饭100克，我不吃辣"}:
            outcome = ParseMealResult(
                value=ParsedMealDTO(
                    items=[
                        ParsedMealItemDTO(
                            item_id="rice-1",
                            food_name="米饭",
                            catalog_query="米饭",
                            grams=None if normalized == "米饭" else Decimal("100"),
                        )
                    ]
                ),
                metadata=_metadata(),
            )
            self._record_call("parse_meal", outcome)
            return outcome
        return await super().parse_meal(request)


def _metadata(
    *,
    usage: ProviderUsageDTO | None = None,
    latency_ms: int = 0,
    model_alias: str = "fake-reasoning-v1",
) -> ProviderCallMetadataDTO:
    return ProviderCallMetadataDTO(
        model_alias=model_alias,
        usage=usage
        or ProviderUsageDTO(prompt_tokens=0, completion_tokens=0, cost_usd=Decimal("0")),
        latency_ms=latency_ms,
    )


def _next_parse_outcome(outcomes: deque[ParseOutcome]) -> ParseOutcome:
    if outcomes:
        return outcomes.popleft()
    return ProviderCallError(
        kind=ProviderFailureKind.PERMANENT,
        code="FAKE_UNSCRIPTED_CALL",
        safe_message="No scripted parse_meal outcome is available.",
    )


def _next_correction_outcome(outcomes: deque[CorrectionOutcome]) -> CorrectionOutcome:
    if outcomes:
        return outcomes.popleft()
    return ProviderCallError(
        kind=ProviderFailureKind.PERMANENT,
        code="FAKE_UNSCRIPTED_CALL",
        safe_message="No scripted apply_correction outcome is available.",
    )


def _next_weekly_review_outcome(
    outcomes: deque[WeeklyReviewOutcome],
) -> WeeklyReviewOutcome:
    if outcomes:
        return outcomes.popleft()
    return ProviderCallError(
        kind=ProviderFailureKind.PERMANENT,
        code="FAKE_UNSCRIPTED_CALL",
        safe_message="No scripted generate_weekly_review outcome is available.",
    )
