# 用 Langfuse 排查 Agent 执行

[返回功能学习总目录](README.md)

一次请求里可能有模型等待、数据读写、追问和报告校验。Trace 把这些操作串起来，Span 表示其中一段有起止时间的工作。先通过[运行日志](feature-operational-logging.md)定位请求，再看执行走了哪条分支。

## 能解决什么问题

例如用户补充「米饭 150 克」后，页面仍显示旧问题。先确认补答请求是否到达，再看读取检查点、执行恢复和返回报告分别是否完成。若延迟发生在模型调用前，重复提交可能制造额外请求。

```text
请求进入 → 创建或恢复追踪上下文 → 读取会话与检查点
        → 模型解析或复用已有结果 → 工具校验 → 更新状态及事件
        → 完成追踪，独立处理导出失败
```

## 从哪段代码开始

| 要检查的环节 | 代码和判断方法 |
|---|---|
| 请求、补答和异步执行 | [agent/api.py](../../backend/app/agent/api.py) 的 `agent.input.prepare` 包含预读检查点。后台任务接手根 Span 的结束责任，HTTP 响应结束后执行仍可能继续 |
| 节点和工具 | [餐食与规划图](../../backend/app/agent/graph.py)按实际路径执行。`catalog_and_nutrition` 是沿用的节点名，当前进入 `_resolve` 做整份估算与校验。名称中出现「目录」不表示执行了旧食物库检索 |
| 模型调用 | [文字适配器](../../backend/app/providers/reasoning/deepseek.py)区分首轮解析、缺项补估和餐单生成。[图片摘要](../../backend/app/providers/vision/tracing.py)限制可导出的观察字段。美元与人民币计量分开看 |
| 状态恢复 | [检查点包装器](../../backend/app/agent/checkpoint_tracing.py)委托真实存储，记录操作边界，保留正常的图中断信号 |
| 背景清理 | [保留任务](../../backend/app/agent/retention.py)抑制单项追踪，有实际工作或失败时才导出批次摘要。批次耗时看 `latency.ms`，空轮询不产生业务 Trace |

[追踪实现](../../backend/app/core/tracing.py)用 `ContextVar` 隔离并发任务，用 `@traced` 包围函数。异步迭代器创建时尚未读完数据，计时需要覆盖实际迭代。取消、异常和等待补答必须保留原有语义。

开发 Langfuse 可能展示受限、清洗后的餐食文字和模型摘要。清洗无法保证完整匿名，验证时使用合成样本。禁止上传原图、图片引用、密钥、完整提示词、模型思维链或完整图状态。生产追踪按[环境校验](../../backend/app/core/config.py)和指标白名单配置。

## 在本机启动

1. 从仓库根目录准备[独立 Compose](../../docker-compose.langfuse.yml) 的配置。保留已有文件，避免更换数据库密码和加密密钥。

```bash
[ -f .env.langfuse ] || cp .env.langfuse.example .env.langfuse
```

2. 首次配置时，分别为 PostgreSQL、ClickHouse、Redis、MinIO、NextAuth 和 Salt 生成独立随机值，可用 `openssl rand -hex 32`。`LANGFUSE_ENCRYPTION_KEY` 需 64 位十六进制。仅写入未提交的本地文件。

```bash
docker compose --env-file .env.langfuse -f docker-compose.langfuse.yml up -d --wait
curl -fsS http://127.0.0.1:3001/api/public/health
```

3. 打开[本地 Langfuse](http://127.0.0.1:3001)，创建或选择项目，从项目设置取得 API Keys。将 `LANGFUSE_PUBLIC_KEY`、`LANGFUSE_SECRET_KEY` 和独立生成的 `TRACING_HMAC_KEY` 写入 `backend/.env`。同时配置下列非密钥字段后重启后端。

```dotenv
TRACING_ENABLED=true
TRACING_BACKEND=langfuse
TRACING_SERVICE_NAME=food-agent-backend
TRACING_SERVICE_VERSION=local-dev
LANGFUSE_BASE_URL=http://127.0.0.1:3001
LANGFUSE_ENVIRONMENT=development
```

若后端健康但没有 Trace，依次核对服务健康、项目密钥、地址和启动时的追踪开关。宿主机上的回环地址不能直接作为另一个容器内的宿主机地址。

## 验证方法

在 `backend/` 运行下列测试，检查中断恢复、异步上下文隔离、导出故障、图片字段和清理批次。

```bash
uv run pytest -q tests/unit/test_tracing_coverage.py tests/unit/test_agent_trace_operations.py \
  tests/unit/test_input_trace_lifecycle.py tests/unit/test_vision_trace_payloads.py tests/unit/test_retention_batch.py
```

联调时可在本机使用 Fake Provider，走用户端分析和补答，检查同一次操作的上下文、时间线与安全字段。健康检查成功只证明服务可达。要确认数据实际写入，仍需在对应项目看到本次请求。

## 可选操作：把离线报告导入数据集

在 `backend/` 先按[离线评测说明](../../backend/evals/README.md)生成默认的整份估算报告。下列命令只在本机校验报告，不写入 Langfuse。

```bash
uv run python -m evals.run verify --report /tmp/serving-report.json
```

确需发布时，先确认授权、目标项目和导出字段。[数据集客户端](../../backend/evals/langfuse_v3.py)从进程环境读取 `LANGFUSE_BASE_URL`、`LANGFUSE_PUBLIC_KEY` 和 `LANGFUSE_SECRET_KEY`。确认这些值指向预期项目后，以下命令才会把报告写入该项目。

```bash
uv run python -m evals.run publish --report /tmp/serving-report.json --publish-langfuse --as-dataset
```

[导入逻辑](../../backend/evals/langfuse_dataset.py)分别处理合成回归和经独立审核的真实文字回放。旧版食物检索分数仅作[历史对照](../verification/README.md)。
