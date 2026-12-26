"""Natural portions are estimates. User weights remain authoritative."""
import asyncio
import json
import uuid
from types import SimpleNamespace
from unittest.mock import Mock
from decimal import Decimal

import pytest

from app.agent.graph import MealAnalysisGraph
from app.agent.service import AgentService, InvalidMealCorrection
from app.agent.state import AgentGraphKind
from app.providers.reasoning.dto import ParsedMealDTO
from app.providers.reasoning.fake import FakeReasoningModelProvider
from tests.unit.test_runtime_foundation import _initial_state


def analyze(text, *items, missing_fields=()):
    provider = FakeReasoningModelProvider()
    provider.queue_parse_result(ParsedMealDTO.model_validate({"items": items, "missing_fields": missing_fields}))
    graph = MealAnalysisGraph(provider=provider, tools=object())
    return graph, asyncio.run(graph.ainvoke(_initial_state(text)))


EGG = {"item_id": "egg", "food_name": "水煮蛋"}
RICE = {"item_id": "rice", "food_name": "米饭"}
SERVING = {"energy_kcal": 72, "protein_g": 6.3, "fat_g": 4.8, "carbohydrate_g": 0.4}


@pytest.mark.parametrize("food,method,expected", [
    ("煮蛋", "水煮", "水煮蛋"),
    ("水煮 煮蛋", None, "水煮蛋"),
    ("红烧 烧排骨", "红烧", "红烧排骨"),
    ("炒饭 炒面", None, "炒饭 炒面"),
    ("水煮蛋", "水煮", "水煮蛋"),
    ("水煮鸡蛋", "煮", "水煮鸡蛋"),
    ("蒸鱼", "清蒸", "清蒸鱼"),
    ("西兰花", "清炒", "清炒西兰花"),
    ("鸡胸肉", "生", "生鸡胸肉"),
    ("boiled egg", "Boiled", "boiled egg"),
    ("chicken breast", "roasted", "roasted chicken breast"),
    ("面包", "全麦", "全麦面包"),
    ("米饭", None, "米饭"),
])
def test_combines_preparation_once_across_report_fields(food, method, expected):
    _, state = analyze("一份食物 55g", {
        **EGG, "food_name": food, "preparation": method, "grams": 55, "nutrition": SERVING,
    })
    assert state.items[0].normalized_name == expected
    assert state.report["understood_items"][0]["name"] == state.report["items"][0]["name"] == expected


def test_grams_only_reuses_the_initial_totals_through_checkpoint_round_trips():
    values = {"energy_kcal": 174, "protein_g": 3.9, "fat_g": 0.5, "carbohydrate_g": 38.7}
    graph, initial = analyze("米饭150克", {**RICE, "grams": 150, "nutrition": values})
    state = initial
    for grams, kcal in [("100", "116.0"), ("1", "1.2"), ("150", "174.0")]:
        state = type(state).model_validate_json(state.model_dump_json())
        state = asyncio.run(graph.ainvoke(state, resume={"corrections": {
            "rice": {"grams": grams, "name": "米饭"},
        }}))
        assert state.status.value == "completed"
        assert state.report["totals"]["energy_kcal"] == kcal
        assert state.budget.model_calls == initial.budget.model_calls == 1
        assert state.budget.estimated_cost_usd == initial.budget.estimated_cost_usd
    assert state.report["totals"] == initial.report["totals"]
    assert state.items[0].original_serving == {**initial.report["totals"], "grams": "150"}
    assert "original_serving" not in state.report["items"][0]

    renamed = asyncio.run(graph.ainvoke(state, resume={"corrections": {
        "rice": {"grams": "100", "name": "鸡胸肉"},
    }}))
    assert renamed.items[0].original_serving is None
    assert renamed.report["totals"]["energy_kcal"] == "165.0"
    assert renamed.budget.model_calls == 2
    resized = asyncio.run(graph.ainvoke(renamed, resume={"corrections": {"rice": {"grams": "50"}}}))
    assert resized.report["totals"]["energy_kcal"] == "82.5"
    assert resized.budget.model_calls == 2


@pytest.mark.parametrize("corrections", [
    {}, {"other": {"grams": 50}}, {"egg": {"name": " "}}, {"egg": {"name": "a" * 201}},
    {"egg": {"name": 1}}, {"egg": {"grams": 50, "energy_kcal": 0}},
    {"egg": {"exclude": True, "grams": 50}}, {"egg": {"exclude": 1}},
])
def test_invalid_corrections_fail_before_starting_a_new_run(corrections):
    _, state = analyze("水煮蛋 50g", {**EGG, "grams": 50, "nutrition": SERVING})

    class Reader:
        async def aget_state(self, thread_id):
            return state

    with pytest.raises(InvalidMealCorrection):
        asyncio.run(AgentService(repository=object()).resume_payload_for_text(
            graph=Reader(), thread_id=state.thread_id, text=json.dumps({"corrections": corrections})
        ))


@pytest.mark.parametrize("text", ["水煮蛋一个", "一个水煮蛋", "水煮蛋1个"])
def test_estimated_weight_survives_report_but_not_user_correction(text):
    graph, state = analyze(text, {**EGG, "grams": 50, "nutrition": SERVING})
    assert state.status.value == "completed" and state.budget.model_calls == 1
    assert state.report["items"][0]["is_estimated"] is True
    assert state.report["items"][0]["grams"] == "50"
    corrected = asyncio.run(graph.ainvoke(state, resume={"corrections": {"egg": {"grams": "60"}}}))
    assert corrected.report["items"][0]["is_estimated"] is False
    assert corrected.report["items"][0]["grams"] == "60"


@pytest.mark.parametrize("sep", ["，", " "])
def test_mixed_text_keeps_estimates_separate_from_user_weights(sep):
    _, state = analyze(f"水煮蛋一个{sep}米饭120克",
                       {**EGG, "quantity_text": "一个", "grams": 50},
                       {**RICE, "quantity_text": "120g", "grams": 120})
    assert [(i.grams, i.is_estimated) for i in state.items] == [(50, True), (120, False)]


def test_weight_override_invalidates_inconsistent_nutrition():
    _, state = analyze("水煮蛋0.1公斤", {**EGG, "grams": 50, "nutrition": SERVING})
    assert state.report["items"][0]["is_estimated"] is False
    assert state.items[0].grams == 100
    assert Decimal(state.report["totals"]["energy_kcal"]) == 155


def test_per_piece_weight_does_not_replace_total():
    _, state = analyze("水煮蛋两个，每个50克", {**EGG, "grams": 100})
    assert state.items[0].grams == 100


def test_batch_portion_fallback_or_clarify_if_unknown():
    _, state = analyze("水煮蛋一个，米饭一盘", {**EGG, "quantity_text": "一个"}, {**RICE, "quantity_text": "一盘"})
    assert state.budget.model_calls == 2
    assert state.items[0].grams == 50 and state.items[0].is_estimated
    assert [(q.item_id, q.field) for q in state.clarification_questions] == [("rice", "grams")]


@pytest.mark.parametrize("structured", [False, True])
def test_natural_followup_estimates_only_the_missing_serving(structured):
    graph, state = analyze("米饭", RICE)
    assert state.status.value == "waiting_input"

    class Reader:
        async def aget_state(self, thread_id):
            return state

    text = json.dumps({"answers": {"rice": {"grams": "半碗"}}}) if structured else "半碗"
    answer = asyncio.run(AgentService(repository=object()).resume_payload_for_text(
        graph=Reader(), thread_id=state.thread_id, text=text))
    assert answer == {"answers": {"rice": {"portion": "半碗"}}}
    completed = asyncio.run(graph.ainvoke(state, resume=answer))
    assert completed.status.value == "completed"
    assert completed.items[0].grams == 75 and completed.items[0].is_estimated


def test_missing_amount_does_not_trigger_an_inedible_parts_prompt():
    _, state = analyze("米饭", RICE, missing_fields=[
        {"item_id": "rice", "field": "edible_portion", "prompt_key": "weight"},
    ])
    assert [q.field for q in state.clarification_questions] == ["grams"]


def test_unknown_food_needs_identity_before_weight():
    _, state = analyze("不清楚吃了什么", {"item_id": "unknown", "food_name": "未知食物"})
    assert [q.field for q in state.clarification_questions] == ["preparation"]
    assert not state.report["items"]


@pytest.mark.parametrize("grams", [None, 50])
def test_run_status_is_not_committed_without_the_corresponding_report(grams):
    _, state = analyze("水煮蛋" if grams is None else "水煮蛋一个", {**EGG, "grams": grams})
    run = SimpleNamespace(id=uuid.uuid4(), thread_id=state.thread_id, status="running",
                          model_calls=0, graph_steps=0, tool_calls=0, elapsed_ms=0, estimated_cost_usd=0)
    repo = Mock()
    repo.get_run_for_user.return_value = run
    repo.get_thread_for_user.return_value = SimpleNamespace(deleted_at=None)
    repo.next_event_seq_for_thread_for_user.return_value = 1
    visible = []

    def commit():
        if run.status in {"completed", "waiting_input"}:
            visible.append(repo.add_event.call_args.args[0].payload.get("report"))

    service = AgentService(repository=repo, commit=commit)
    service._finish_run(run=run, user_id=state.user_id, previous=None, finished=state,
                        graph_kind=AgentGraphKind.MEAL_ANALYSIS)
    assert visible == [state.report]
