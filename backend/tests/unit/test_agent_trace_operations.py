"""Business operation names and trace summaries must survive Langfuse export."""

import asyncio
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.agent.api import _execute
from app.agent.state import AgentGraphKind
from app.core.config import Settings
from app.core.tracing import create_tracing_runtime, tracing_scope
from app.retrieval.service import PersonalContextService


class RecordingObservation:
    def __init__(self, payload):
        self.payload = payload
        self.updates = []
        self.trace_io = []
        self.ends = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def update(self, **payload):
        self.updates.append(payload)

    def set_trace_io(self, **payload):
        self.trace_io.append(payload)

    def end(self):
        self.ends += 1


class RecordingLangfuse:
    def __init__(self):
        self.observations = []

    def start_as_current_observation(self, **payload):
        observation = RecordingObservation(payload)
        self.observations.append(observation)
        return observation

    def flush(self):
        pass

    def shutdown(self):
        pass


def tracing_runtime(client):
    return create_tracing_runtime(
        Settings(
            _env_file=None,
            tracing_enabled=True,
            tracing_backend="langfuse",
            tracing_hmac_key="test-hmac-key",
            tracing_service_name="food-agent",
            tracing_service_version="test",
            langfuse_public_key="pk-lf-test",
            langfuse_secret_key="sk-lf-test",
            langfuse_base_url="http://127.0.0.1:3001",
        ),
        langfuse_client=client,
    )


@pytest.mark.parametrize(
    ("command", "operation", "label"),
    [
        ({"text": "米饭 100 克"}, "meal_analysis.text", "餐食分析 · 文字输入"),
        ({"image_reference": object()}, "meal_analysis.image", "餐食分析 · 图片识别"),
        ({"resume_payload": {"answers": {}}}, "meal_analysis.resume", "餐食分析 · 补充信息"),
        ({"resume_payload": {"corrections": {}}}, "meal_analysis.correct", "餐食分析 · 修正结果"),
        ({"graph_kind": AgentGraphKind.DIET_PLANNING}, "diet_planning.generate", "饮食规划 · 生成餐单"),
        (
            {"graph_kind": AgentGraphKind.DIET_PLANNING, "resume_payload": {"feedback": "换一道菜"}},
            "diet_planning.adjust",
            "饮食规划 · 调整餐单",
        ),
        (
            {"graph_kind": AgentGraphKind.DIET_PLANNING, "resume_payload": {"slot": "lunch"}},
            "diet_planning.resume",
            "饮食规划 · 补充信息",
        ),
    ],
)
def test_execution_exports_distinct_operation_and_trace_summary(command, operation, label):
    client = RecordingLangfuse()
    tracing = tracing_runtime(client)
    completed = SimpleNamespace(status="completed", model_calls=1, tool_calls=2, elapsed_ms=50)
    service = SimpleNamespace(execute_run=AsyncMock(return_value=completed))
    runtime = SimpleNamespace(
        tracing=tracing,
        supervisor=SimpleNamespace(
            claim=Mock(return_value=SimpleNamespace(holder_id="attempt")), release=Mock(),
        ),
        graph=SimpleNamespace(for_kind=lambda _kind: object()),
    )

    asyncio.run(_execute(
        service=service, runtime=runtime, run_id=uuid.uuid4(), user_id=uuid.uuid4(), **command,
    ))

    observation, = client.observations
    assert observation.payload["name"] == label
    assert observation.payload["metadata"]["operation.name"] == operation
    assert observation.updates[0]["input"]["operation"] == operation
    assert observation.trace_io == observation.updates
    assert observation.trace_io[-1]["output"] == {
        "status": "completed", "model_calls": 1, "tool_calls": 2, "elapsed_ms": 50,
    }
    assert "米饭" not in str(observation.payload)
    service.execute_run.assert_awaited_once()


def test_only_run_summary_updates_trace_io_and_uses_same_redaction():
    client = RecordingLangfuse()
    tracing = tracing_runtime(client)
    with tracing.span("agent.run", {"operation.name": "meal_analysis.text"}) as run:
        run.update(input={"email": "test@example.com", "api_key": "hidden"})
        with tracing.span("agent.provider", {"provider.model": "test-model"}) as provider:
            provider.update(input={"message": "子步骤"}, output={"items": []})
        run.update(output={"status": "completed"})

    root, child = client.observations
    assert root.trace_io == [
        {"input": {"email": "[email redacted]", "api_key": "[redacted]"}},
        {"output": {"status": "completed"}},
    ]
    assert child.trace_io == []
    assert child.payload["name"] == "模型调用"
    assert child.payload["as_type"] == "generation"


def test_operation_label_never_uses_arbitrary_attribute_text():
    client = RecordingLangfuse()
    with tracing_runtime(client).span("agent.run", {"operation.name": "unexpected meal text"}):
        pass
    assert client.observations[0].payload["name"] == "agent.run"


@pytest.mark.parametrize(
    ("name", "attributes", "label", "kind"),
    [
        ("agent.provider", {"node.name": "parse_meal"}, "模型理解 · 识别食物与份量", "generation"),
        ("agent.provider", {"node.name": "estimate_foods"}, "模型估算 · 整份餐食营养", "generation"),
        ("agent.provider", {"node.name": "suggest_meals"}, "模型生成 · 推荐餐单", "generation"),
        ("graph.meal.catalog_and_nutrition", {}, "餐食分析节点 · 估算整份营养并校验", "span"),
        ("agent.provider", {"node.name": "apply_correction"}, "模型理解 · 解析餐食修正", "generation"),
        ("agent.provider", {"node.name": "generate_weekly_review"}, "模型生成 · 饮食周复盘", "generation"),
        ("agent.provider", {"node.name": "arbitrary user text"}, "模型调用", "generation"),
        ("nutrition.hybrid_search", {}, "营养检索 · 匹配食物目录", "span"),
        ("nutrition.search_food_catalog", {}, "营养工具 · 查询食物目录", "span"),
        ("nutrition.calculate_nutrition", {}, "营养计算 · 计算热量与营养素", "span"),
        ("nutrition.validate_nutrition_result", {}, "结果校验 · 校验营养结果", "span"),
        ("agent.input.prepare", {}, "输入处理 · 解析补充信息与读取检查点", "span"),
        ("context.retrieve", {"node.name": "context.before_parse"}, "个人上下文 · 解析前读取偏好与历史", "span"),
        ("context.retrieve", {"node.name": "context.after_catalog"}, "个人上下文 · 目录匹配后更新上下文", "span"),
        ("graph.meal.deterministic_validation", {}, "餐食分析节点 · 校验报告完整性", "span"),
    ],
)
def test_step_labels_preserve_internal_identity_and_generation_metrics(name, attributes, label, kind):
    client = RecordingLangfuse()
    tracing = tracing_runtime(client)
    attributes = {**attributes, "provider.model": "test-model"}
    with tracing.span("agent.run", {"operation.name": "meal_analysis.text"}) as run:
        run.update(input={"kind": "text"})
        with tracing.span(name, attributes) as step:
            step.update(output={"result": "ok"})
            if kind == "generation":
                step.update(
                    usage_details={"input": 10, "output": 5, "total": 15},
                    cost_details={"total": 0.01},
                )
        run.update(output={"status": "completed"})

    root, child = client.observations
    assert child.payload["name"] == label
    assert child.payload["as_type"] == kind
    assert child.payload["metadata"]["span.name"] == name
    if kind == "generation":
        assert child.payload["model"] == "test-model"
        assert child.updates[-1]["usage_details"] == {"input": 10, "output": 5, "total": 15}
        assert child.updates[-1]["cost_details"] == {"total": 0.01}
    else:
        assert "model" not in child.payload
    assert child.trace_io == []
    assert root.trace_io == [{"input": {"kind": "text"}}, {"output": {"status": "completed"}}]


@pytest.mark.parametrize("failed", [False, True])
def test_transferred_langfuse_root_ends_once_with_safe_result(failed):
    from app.core.tracing import trace_operation

    client = RecordingLangfuse()
    tracing = tracing_runtime(client)
    with trace_operation(tracing, "agent.run", {"operation.name": "meal_analysis.resume"}) as operation:
        operation.transfer()
    root, = client.observations
    assert root.payload["end_on_exit"] is False
    assert root.ends == 0
    operation.finish(failed=failed)
    operation.finish()
    assert root.ends == 1
    if failed:
        assert root.updates[-1] == {"output": {"status": "failed"}, "metadata": {"status.code": "failed"}, "level": "ERROR"}
        assert root.trace_io[-1] == {"output": {"status": "failed"}}


def test_context_retrieval_emits_only_a_pre_parse_span_without_input():
    client = RecordingLangfuse()
    memories = Mock()
    history = Mock()
    memories.list_memories.return_value = []
    history.list_personal_history.return_value = []
    context = PersonalContextService(memory_service=memories, repository=history)
    user_id = uuid.uuid4()
    with tracing_scope(tracing_runtime(client)):
        assert context.retrieve(user_id=user_id, query="sensitive food preference") == []
    history.list_personal_history.assert_called_once_with(user_id=user_id, query="sensitive food preference", limit=3)
    observation, = client.observations
    assert observation.payload["name"] == "个人上下文 · 解析前读取偏好与历史"
    assert observation.payload["metadata"]["node.name"] == "context.before_parse"
    assert "sensitive food preference" not in str((observation.payload, observation.updates))
    assert str(user_id) not in str((observation.payload, observation.updates))
