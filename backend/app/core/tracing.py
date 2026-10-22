"""Allowlisted Phoenix metrics and bounded, sanitized development Langfuse payloads."""

from __future__ import annotations

import hashlib
import hmac
import re
import functools
import inspect
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from typing import Any, Protocol, cast, Callable

from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import SERVICE_NAME, SERVICE_VERSION, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SpanExporter, SpanProcessor, SimpleSpanProcessor

from app.core.config import ConfigurationError, Settings


ALLOWED_ATTRIBUTE_KEYS = frozenset(
    {
        "app.version",
        "graph.version",
        "prompt.version",
        "tool.version",
        "tracing.version",
        "node.name",
        "operation.name",
        "tool.name",
        "provider.model",
        "status.code",
        "error.code",
        "count.model_calls",
        "count.tool_calls",
        "token.input",
        "token.output",
        "cost.usd",
        "cost.cny",
        "cost.currency",
        "count.inputs",
        "latency.ms",
        "thread.fingerprint",
        "retrieval.version",
        "match.channel",
        "fallback.code",
        "latency.bucket",
        "index.health",
        "index.version",
        "count.deleted_threads",
        "count.cleared_checkpoint_namespaces",
        "count.deleted_events",
        "count.deleted_runs",
        "count.deleted_images",
        "count.deleted_memories",
        "count.failed_memory_deletions",
        "count.provisioned_memories",
        "count.failed_memory_provisions",
    }
)


_AGENT_OPERATION_LABELS = {
    "meal_analysis.text": "餐食分析 · 文字输入",
    "meal_analysis.image": "餐食分析 · 图片识别",
    "meal_analysis.resume": "餐食分析 · 补充信息",
    "meal_analysis.correct": "餐食分析 · 修正结果",
    "diet_planning.generate": "饮食规划 · 生成餐单",
    "diet_planning.adjust": "饮食规划 · 调整餐单",
    "diet_planning.resume": "饮食规划 · 补充信息",
}


_PROVIDER_OPERATION_LABELS = {
    "parse_meal": "模型理解 · 识别食物与份量",
    "apply_correction": "模型理解 · 解析餐食修正",
    "generate_weekly_review": "模型生成 · 饮食周复盘",
}

_STEP_LABELS = {
    "nutrition.hybrid_search": "营养检索 · 匹配食物目录",
    "nutrition.search_food_catalog": "营养工具 · 查询食物目录",
    "nutrition.calculate_nutrition": "营养计算 · 计算热量与营养素",
    "nutrition.validate_nutrition_result": "结果校验 · 校验营养结果",
    "agent.input.prepare": "输入处理 · 解析补充信息与读取检查点",
    "agent.vision": "图片识别 · 理解食物与份量",
    "agent.embedding": "向量模型 · 生成检索向量",
    "checkpoint.read": "状态存储 · 读取检查点",
    "checkpoint.write": "状态存储 · 保存检查点",
    "checkpoint.writes": "状态存储 · 保存节点写入",
    "checkpoint.list": "状态存储 · 查询检查点历史",
    "checkpoint.delete": "状态存储 · 清理检查点",
    "retention.sweep": "后台维护 · 数据清理批次摘要",
    "image.validate": "图片安全 · 解码校验与清除元数据",
    "image.delete": "图片安全 · 删除临时图片",
    "records.save": "餐食记录 · 确认并保存",
    "records.update": "餐食记录 · 修正已存记录",
    "records.delete": "餐食记录 · 删除记录",
    "planning.archive": "计划归档 · 保存餐单版本",
    "planning.target": "饮食规划 · 计算每日目标",
    "planning.compose": "饮食规划 · 组合餐单与调整份量",
    "planning.validate": "饮食规划 · 校验餐单",
    "planning.profile": "饮食规划 · 保存规划资料",
    "planning.identities": "饮食规划 · 确认可替换食物",
    "planning.recipes": "饮食规划 · 查找替换菜谱",
    "planning.replace": "饮食规划 · 替换指定餐次",
    "context.retrieve": "个人上下文 · 检索饮食偏好",
    "memory.capture": "长期记忆 · 提取明确偏好",
    "memory.create": "长期记忆 · 创建偏好",
    "memory.update": "长期记忆 · 更新偏好",
    "memory.delete": "长期记忆 · 删除偏好",
    "memory.provision": "长期记忆 · 处理写入与重试",
    "memory.cleanup": "长期记忆 · 处理删除与重试",
    "mem0.create": "记忆服务 · 写入偏好",
    "mem0.resolve": "记忆服务 · 核对待确认写入",
    "mem0.update": "记忆服务 · 更新偏好",
    "mem0.delete": "记忆服务 · 删除偏好",
    "mem0.search": "记忆服务 · 检索偏好",
    "weekly.run": "周复盘 · 生成饮食回顾",
}

for _prefix, _nodes in {
    "meal": {
        "prepare_input": "准备输入与恢复状态", "personal_context": "读取个人上下文",
        "vision_recognition": "识别餐食图片", "text_parsing": "理解餐食文字",
        "catalog_and_nutrition": "匹配目录并计算营养", "deterministic_validation": "校验报告完整性",
        "prepare_clarification": "准备追问", "clarification": "等待补充并恢复执行", "report": "生成分析报告",
    },
    "plan": {
        "read_profile": "读取规划资料", "calculate_targets": "计算饮食目标", "save_profile": "保存规划资料",
        "compose_plan": "组合每日餐单", "validate_plan": "校验计划", "prepare_clarification": "准备追问",
        "clarification": "等待选择并恢复执行", "adjust_plan": "处理餐单调整", "complete": "完成规划",
    },
    "weekly": {
        "validate_facts": "校验已记录事实", "admit": "检查生成额度", "call_provider": "调用复盘模型",
        "validate_semantics": "校验建议安全性", "prepare_retry": "准备受控重试", "complete": "完成复盘",
        "abstain": "停止生成并返回安全结果",
    },
}.items():
    for _node, _label in _nodes.items():
        _STEP_LABELS[f"graph.{_prefix}.{_node}"] = f"{'餐食分析' if _prefix == 'meal' else '饮食规划' if _prefix == 'plan' else '周复盘'}节点 · {_label}"


def _langfuse_display_name(name: str, metadata: Mapping[str, object]) -> str:
    if name == "context.retrieve":
        return (
            "个人上下文 · 目录匹配后更新上下文"
            if metadata.get("node.name") == "context.after_catalog"
            else "个人上下文 · 解析前读取偏好与历史"
        )
    if name == "agent.run":
        operation = metadata.get("operation.name")
        return _AGENT_OPERATION_LABELS.get(operation, name) if isinstance(operation, str) else name
    if name == "agent.provider":
        operation = metadata.get("node.name")
        return (
            _PROVIDER_OPERATION_LABELS.get(operation, "模型调用")
            if isinstance(operation, str) else "模型调用"
        )
    if name == "agent.embedding":
        if metadata.get("node.name") == "embedding.query":
            return "向量模型 · 生成查询向量"
        if metadata.get("node.name") == "embedding.document":
            return "向量模型 · 生成目录索引向量"
    return _STEP_LABELS.get(name, name)


class TracingRuntime(Protocol):
    """The only telemetry surface available to runtime wiring."""

    @contextmanager
    def span(self, name: str, attributes: Mapping[str, object], *, end_on_exit: bool = True) -> Iterator[TracingSpan]: ...

    def scoped_hmac(self, value: str) -> str: ...

    def flush(self) -> None: ...

    def shutdown(self) -> None: ...


class LangfuseClient(Protocol):
    def start_as_current_observation(self, **payload: object) -> Any: ...

    def flush(self) -> None: ...

    def shutdown(self) -> None: ...


class TracingSpan(Protocol):
    """Narrow mutation surface for structured, sanitized observation payloads."""

    def update(
        self,
        *,
        input: object | None = None,
        output: object | None = None,
        usage_details: Mapping[str, int] | None = None,
        cost_details: Mapping[str, float] | None = None,
        attributes: Mapping[str, object] | None = None,
    ) -> None: ...

    def end(self) -> None: ...


class _NoopTracingSpan:
    def end(self) -> None:
        return None

    def update(
        self,
        *,
        input: object | None = None,
        output: object | None = None,
        usage_details: Mapping[str, int] | None = None,
        cost_details: Mapping[str, float] | None = None,
        attributes: Mapping[str, object] | None = None,
    ) -> None:
        return None


class _LangfuseTracingSpan:
    def __init__(self, observation: Any, *, run_summary: bool = False) -> None:
        self._observation = observation
        self._run_summary = run_summary

    def end(self) -> None:
        try:
            self._observation.end()
        except Exception:
            pass

    def update(
        self,
        *,
        input: object | None = None,
        output: object | None = None,
        usage_details: Mapping[str, int] | None = None,
        cost_details: Mapping[str, float] | None = None,
        attributes: Mapping[str, object] | None = None,
    ) -> None:
        payload: dict[str, object] = {}
        if input is not None:
            payload["input"] = _sanitize_trace_payload(input)
        if output is not None:
            payload["output"] = _sanitize_trace_payload(output)
        if usage_details is not None:
            payload["usage_details"] = dict(usage_details)
        if cost_details is not None:
            payload["cost_details"] = dict(cost_details)
        if attributes is not None:
            payload["metadata"] = _allowlisted_attributes(attributes)
            if attributes.get("status.code") == "failed":
                payload["level"] = "ERROR"
        if payload:
            self._safe_update(**payload)
            if self._run_summary:
                trace_io = {key: value for key, value in payload.items() if key in {"input", "output"}}
                if trace_io:
                    # Langfuse Web 3.x reads trace I/O separately from observation I/O.
                    # The pinned SDK 4.14 retains this legacy compatibility API.
                    try:
                        self._observation.set_trace_io(**trace_io)
                    except Exception:
                        pass

    def _safe_update(self, **payload: object) -> None:
        try:
            self._observation.update(**payload)
        except Exception:
            pass


class _OtelTracingSpan(_NoopTracingSpan):
    def __init__(self, span: Any) -> None:
        self._span = span

    def end(self) -> None:
        self._span.end()

    def update(self, **payload: Any) -> None:
        for key, value in _allowlisted_attributes(payload.get("attributes") or {}).items():
            self._span.set_attribute(key, value)


class DisabledTracingRuntime:
    """Do nothing when tracing is disabled; no exporter or global provider is created."""

    @contextmanager
    def span(self, _name: str, _attributes: Mapping[str, object], *, end_on_exit: bool = True) -> Iterator[TracingSpan]:
        with nullcontext():
            yield _NoopTracingSpan()

    def scoped_hmac(self, _value: str) -> str:
        return "disabled"

    def flush(self) -> None:
        return None

    def shutdown(self) -> None:
        return None


class TracedNutritionToolAdapter:
    """Add fixed, payload-free spans around the graph's deterministic tool port.

    Core tracing deliberately stays independent from nutrition schemas.  The graph already
    receives the narrow tool adapter port, so this structural wrapper can instrument its three
    methods without observing food names, grams, catalog identifiers, or returned nutrients.
    """

    def __init__(self, *, delegate: object, tracing: TracingRuntime) -> None:
        self._delegate = delegate
        self._tracing = tracing

    async def search_food_catalog(self, request: object) -> Any:
        return await self._acall("nutrition.search_food_catalog", "search_food_catalog", request)

    def calculate_nutrition(self, request: object) -> Any:
        return self._call("nutrition.calculate_nutrition", "calculate_nutrition", request)

    def validate_nutrition_result(self, request: object) -> Any:
        return self._call("nutrition.validate_nutrition_result", "validate_nutrition_result", request)

    def _call(self, span_name: str, method_name: str, request: object) -> Any:
        method = getattr(self._delegate, method_name)
        with self._tracing.span(
            span_name,
            {"tool.name": method_name, "tool.version": "nutrition-tools-v1"},
        ):
            return method(request)

    async def _acall(self, span_name: str, method_name: str, request: object) -> Any:
        method = getattr(self._delegate, method_name)
        with self._tracing.span(
            span_name,
            {"tool.name": method_name, "tool.version": "nutrition-tools-v1"},
        ):
            return await method(request)


class AllowlistTracingRuntime:
    """Own a private provider so application instrumentation cannot mutate global state."""

    def __init__(
        self,
        *,
        settings: Settings,
        exporter: SpanExporter | None = None,
    ) -> None:
        collector = _required(settings.tracing_collector_endpoint, "TRACING_COLLECTOR_ENDPOINT")
        service_name = _required(settings.tracing_service_name, "TRACING_SERVICE_NAME")
        service_version = _required(settings.tracing_service_version, "TRACING_SERVICE_VERSION")
        if settings.tracing_hmac_key is None:
            raise ConfigurationError("TRACING_HMAC_KEY is required when tracing is enabled")
        hmac_key = settings.tracing_hmac_key.get_secret_value()
        if not hmac_key:
            raise ConfigurationError("TRACING_HMAC_KEY is required when tracing is enabled")

        resource = Resource.create({SERVICE_NAME: service_name, SERVICE_VERSION: service_version})
        self._provider = TracerProvider(resource=resource)
        self._processor: SpanProcessor = SimpleSpanProcessor(
            exporter or OTLPSpanExporter(endpoint=collector)
        )
        self._provider.add_span_processor(self._processor)
        self._tracer = self._provider.get_tracer("food-agent.runtime")
        self._hmac_key = hmac_key.encode("utf-8")

    @contextmanager
    def span(self, name: str, attributes: Mapping[str, object], *, end_on_exit: bool = True) -> Iterator[TracingSpan]:
        if _TRACING_SUPPRESSED.get():
            yield _NoopTracingSpan()
            return
        with self._tracer.start_as_current_span(
            name, record_exception=False, set_status_on_exception=False, end_on_exit=end_on_exit,
        ) as active_span:
            for key, value in _allowlisted_attributes(attributes).items():
                active_span.set_attribute(key, value)
            with tracing_scope(self):
                yield _OtelTracingSpan(active_span)

    def scoped_hmac(self, value: str) -> str:
        return hmac.new(self._hmac_key, value.encode("utf-8"), hashlib.sha256).hexdigest()

    def flush(self) -> None:
        self._provider.force_flush()

    def shutdown(self) -> None:
        self._provider.shutdown()


class LangfuseTracingRuntime:
    """Send allowlisted spans and sanitized payloads to one development Langfuse project."""

    def __init__(
        self,
        *,
        settings: Settings,
        client: LangfuseClient | None = None,
    ) -> None:
        service_name = _required(settings.tracing_service_name, "TRACING_SERVICE_NAME")
        service_version = _required(settings.tracing_service_version, "TRACING_SERVICE_VERSION")
        if settings.tracing_hmac_key is None:
            raise ConfigurationError("TRACING_HMAC_KEY is required when tracing is enabled")
        hmac_key = settings.tracing_hmac_key.get_secret_value()
        if not hmac_key:
            raise ConfigurationError("TRACING_HMAC_KEY is required when tracing is enabled")
        if client is None:
            if (
                not settings.langfuse_public_key
                or settings.langfuse_secret_key is None
                or not settings.langfuse_base_url
            ):
                raise ConfigurationError("Langfuse tracing credentials are incomplete")
            try:
                from langfuse import Langfuse
            except ImportError as error:
                raise ConfigurationError(
                    "Langfuse tracing requires the backend dev dependency group"
                ) from error
            self._provider: TracerProvider | None = TracerProvider(
                resource=Resource.create(
                    {SERVICE_NAME: service_name, SERVICE_VERSION: service_version}
                )
            )
            client = cast(
                LangfuseClient,
                Langfuse(
                    public_key=settings.langfuse_public_key,
                    secret_key=settings.langfuse_secret_key.get_secret_value(),
                    base_url=settings.langfuse_base_url,
                    environment=settings.langfuse_environment,
                    release=service_version,
                    tracer_provider=self._provider,
                ),
            )
        else:
            self._provider = None
        self._client = cast(LangfuseClient, client)
        self._hmac_key = hmac_key.encode("utf-8")
        self._resource_metadata = {
            "service.name": service_name,
            "service.version": service_version,
        }

    @contextmanager
    def span(self, name: str, attributes: Mapping[str, object], *, end_on_exit: bool = True) -> Iterator[TracingSpan]:
        if _TRACING_SUPPRESSED.get():
            yield _NoopTracingSpan()
            return
        metadata = {
            **self._resource_metadata,
            **_allowlisted_attributes(attributes),
            "span.name": name,
        }
        run_summary = name in {"agent.run", "retention.sweep"}
        display_name = _langfuse_display_name(name, metadata)
        observation_type = "generation" if name in {"agent.provider", "agent.vision", "agent.embedding"} else "span"
        model = metadata.get("provider.model") if observation_type == "generation" else None
        with tracing_scope(self):
            context = None
            span: TracingSpan = _NoopTracingSpan()
            try:
                context = self._client.start_as_current_observation(
                    name=display_name, as_type=observation_type, metadata=metadata,
                    **({"end_on_exit": False} if not end_on_exit else {}),
                    **({"model": model} if isinstance(model, str) else {}),
                )
                observation = context.__enter__()
                span = _LangfuseTracingSpan(observation, run_summary=run_summary)
            except Exception:
                context = None
            try:
                yield span
            except BaseException as error:
                # SDK exception recording would copy arbitrary provider/database messages.
                interrupted = type(error).__name__ in {"GraphInterrupt", "NodeInterrupt"}
                if isinstance(span, _LangfuseTracingSpan):
                    span._safe_update(
                        level="DEFAULT" if interrupted else "ERROR",
                        status_message="等待用户补充" if interrupted else "步骤执行失败",
                        metadata={"status.code": "interrupted" if interrupted else "failed"},
                    )
                raise
            finally:
                if context is not None:
                    try:
                        context.__exit__(None, None, None)
                    except Exception:
                        pass

    def scoped_hmac(self, value: str) -> str:
        return hmac.new(self._hmac_key, value.encode("utf-8"), hashlib.sha256).hexdigest()

    def flush(self) -> None:
        self._client.flush()

    def shutdown(self) -> None:
        self._client.shutdown()


def create_tracing_runtime(
    settings: Settings,
    *,
    exporter: SpanExporter | None = None,
    langfuse_client: LangfuseClient | None = None,
) -> TracingRuntime:
    """Create a remote-only runtime; disabled tracing has no exporter side effect."""

    if not settings.tracing_enabled:
        return DisabledTracingRuntime()
    if settings.tracing_backend == "langfuse":
        return LangfuseTracingRuntime(settings=settings, client=langfuse_client)
    return AllowlistTracingRuntime(settings=settings, exporter=exporter)


_CURRENT_TRACING: ContextVar[TracingRuntime | None] = ContextVar("tracing_runtime", default=None)
_TRACING_SUPPRESSED: ContextVar[bool] = ContextVar("tracing_suppressed", default=False)


@contextmanager
def suppress_tracing() -> Iterator[None]:
    """Aggregate maintenance operations without muting concurrent user requests."""
    token = _TRACING_SUPPRESSED.set(True)
    try:
        yield
    finally:
        _TRACING_SUPPRESSED.reset(token)


def current_tracing(instance: object | None = None) -> TracingRuntime:
    if _TRACING_SUPPRESSED.get():
        return DisabledTracingRuntime()
    candidate = getattr(instance, "_tracing", None)
    if candidate is not None and not isinstance(candidate, DisabledTracingRuntime):
        return cast(TracingRuntime, candidate)
    return _CURRENT_TRACING.get() or DisabledTracingRuntime()


@contextmanager
def tracing_scope(runtime: TracingRuntime) -> Iterator[None]:
    token = _CURRENT_TRACING.set(runtime)
    try:
        yield
    finally:
        _CURRENT_TRACING.reset(token)


class TraceOperation:
    """An operation may outlive its HTTP context, with one explicit background owner."""

    def __init__(self, span: TracingSpan | None) -> None:
        self.span = span or _NoopTracingSpan()
        self.transferred = False
        self._finished = False

    def transfer(self) -> None:
        self.transferred = True

    def update(self, **payload: Any) -> None:
        try:
            self.span.update(**payload)
        except Exception:
            pass

    def finish(self, *, failed: bool = False) -> None:
        if self._finished:
            return
        self._finished = True
        if failed:
            self.update(output={"status": "failed"}, attributes={"status.code": "failed"})
        try:
            self.span.end()
        except Exception:
            pass


@contextmanager
def trace_operation(runtime: TracingRuntime, name: str, attributes: Mapping[str, object]) -> Iterator[TraceOperation]:
    # Detach the SDK context in the creating task; only span.end() may cross tasks.
    # Moving a context manager's __exit__ to a background task would reset foreign tokens.
    with runtime.span(name, attributes, end_on_exit=False) as span:
        operation = TraceOperation(span)
        try:
            yield operation
        except BaseException:
            operation.finish(failed=True)
            raise
        finally:
            if not operation.transferred:
                operation.finish()


def traced(
    name: str, *, model_call: bool = False,
    input_summary: Callable[[Any], object] | None = None,
    output_summary: Callable[[Any], object] | None = None,
) -> Callable[[Any], Any]:
    """Record metrics; payloads require an explicit projection owned by the calling module."""
    def decorate(function: Any) -> Any:
        def summarize(span: TracingSpan | None, projection: Callable[[Any], object] | None, value: object, field: str) -> None:
            if span is None or projection is None:
                return
            try:
                payload = projection(value)
                if field == "input":
                    span.update(input=payload)
                else:
                    span.update(output=payload)
            except Exception:
                # A failed debug projection must not change inference or its original error.
                pass

        def begin(instance: object, args: tuple[Any, ...], kwargs: dict[str, Any]) -> Any:
            attributes: dict[str, object] = {"node.name": name, "tracing.version": "runtime-tracing.v2"}
            if name.startswith("nutrition."):
                attributes["tool.version"] = "nutrition-tools-v1"
            if name == "context.retrieve":
                attributes["node.name"] = (
                    "context.after_catalog" if kwargs.get("catalog_version") is not None else "context.before_parse"
                )
            if model_call:
                attributes["provider.model"] = getattr(instance, "_model", "unknown-model")
            if name == "agent.embedding":
                request = args[0] if args else kwargs.get("request")
                kind = getattr(request, "text_type", None)
                names = getattr(request, "names", None)
                if kind in ("query", "document"):
                    attributes["node.name"] = f"embedding.{kind}"
                if isinstance(names, tuple):
                    attributes["count.inputs"] = len(names)
            return current_tracing(instance).span(name, attributes)

        def finish(span: TracingSpan | None, result: object, started: float) -> None:
            if span is None:
                return
            attributes: dict[str, object] = {
                "latency.ms": int((time.monotonic() - started) * 1000), "status.code": "completed",
            }
            action = getattr(result, "action", None)
            action = getattr(action, "value", action)
            if action in {"PASS", "ASK", "BLOCK", "RELAX", "REPLAN"}:
                attributes["status.code"] = action
            usage_details = None
            if model_call:
                usage = getattr(getattr(result, "metadata", None), "usage", None)
                if usage is not None:
                    input_tokens = getattr(usage, "input_tokens", getattr(usage, "prompt_tokens", 0))
                    input_tokens += getattr(usage, "image_tokens", 0)
                    usage_details = {
                        "input": input_tokens, "output": getattr(usage, "completion_tokens", 0),
                        "total": getattr(usage, "total_tokens", 0) or 0,
                    }
                    # CNY amounts must never be passed into Langfuse's USD cost_details.
                    attributes.update({"cost.currency": "CNY", "cost.cny": float(usage.cost_cny)})
            span.update(attributes=attributes, usage_details=usage_details)
            summarize(span, output_summary, result, "output")

        def safe_finish(span: TracingSpan | None, result: object, started: float) -> None:
            try:
                finish(span, result, started)
            except Exception:
                pass

        if inspect.iscoroutinefunction(function):
            @functools.wraps(function)
            async def async_call(instance: object, *args: Any, **kwargs: Any) -> Any:
                started = time.monotonic()
                with begin(instance, args, kwargs) as span:
                    summarize(span, input_summary, args[0] if args else kwargs.get("request"), "input")
                    result = await function(instance, *args, **kwargs)
                    safe_finish(span, result, started)
                    return result
            return async_call

        @functools.wraps(function)
        def sync_call(instance: object, *args: Any, **kwargs: Any) -> Any:
            started = time.monotonic()
            with begin(instance, args, kwargs) as span:
                summarize(span, input_summary, args[0] if args else kwargs.get("request"), "input")
                result = function(instance, *args, **kwargs)
                safe_finish(span, result, started)
                return result
        return sync_call
    return decorate


class TracingContextMiddleware:
    """Request-local context reaches sync dependencies and copied worker contexts, never globals."""
    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        application = scope.get("app")
        runtime = getattr(getattr(application, "state", None), "agent_runtime", None)
        tracing = getattr(runtime, "tracing", None) or DisabledTracingRuntime()
        with tracing_scope(tracing):
            await self.app(scope, receive, send)


def _required(value: str | None, variable: str) -> str:
    if not value or not value.strip():
        raise ConfigurationError(f"{variable} is required when tracing is enabled")
    return value


def _allowlisted_attributes(attributes: Mapping[str, object]) -> dict[str, Any]:
    """Reject undeclared and unsafe values before a span can observe them."""

    accepted: dict[str, Any] = {}
    for key, value in attributes.items():
        if key not in ALLOWED_ATTRIBUTE_KEYS:
            continue
        if isinstance(value, bool | int | float):
            accepted[key] = value
        elif isinstance(value, str) and value and len(value) <= 128:
            accepted[key] = value
    return accepted


_SENSITIVE_KEY = re.compile(
    r"(?:password|secret|authorization|api[_-]?key|chain[_-]?of[_-]?thought|reasoning_content)",
    re.IGNORECASE,
)
_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_PHONE = re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)")
_BEARER = re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]+", re.IGNORECASE)


def _sanitize_trace_payload(value: object, *, depth: int = 0) -> object:
    """Bound Langfuse payloads and remove credentials and common direct identifiers."""

    if depth >= 5:
        return "[truncated]"
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, str):
        if value.startswith("data:image/") or (len(value) > 4096 and "base64" in value[:64].lower()):
            return "[image omitted]"
        redacted = _BEARER.sub("Bearer [redacted]", value)
        redacted = _EMAIL.sub("[email redacted]", redacted)
        redacted = _PHONE.sub("[phone redacted]", redacted)
        return redacted[:2000] + ("…" if len(redacted) > 2000 else "")
    if isinstance(value, Mapping):
        sanitized: dict[str, object] = {}
        for index, (key, item) in enumerate(value.items()):
            if index >= 30:
                sanitized["[truncated]"] = "too many fields"
                break
            safe_key = str(key)[:128]
            sanitized[safe_key] = (
                "[redacted]"
                if _SENSITIVE_KEY.search(safe_key)
                else _sanitize_trace_payload(item, depth=depth + 1)
            )
        return sanitized
    if isinstance(value, (list, tuple)):
        items = [_sanitize_trace_payload(item, depth=depth + 1) for item in value[:20]]
        if len(value) > 20:
            items.append("[truncated]")
        return items
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        return _sanitize_trace_payload(model_dump(mode="json"), depth=depth + 1)
    return _sanitize_trace_payload(str(value), depth=depth + 1)
