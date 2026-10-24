# Agent 可观测性与本地 Langfuse

本功能让开发者在本机查看 Agent 的调用轨迹。Phoenix 只接收白名单运行指标；开发 Langfuse 还接收经过规则清洗和长度限制的用户文字、模型 JSON 与食物检索结果。规则清洗不等于完整匿名化，不应输入真实敏感信息；原图、完整提示词和完整思维链不作为调试载荷上传。

## 核心能力

- `TRACING_ENABLED=false` 时完全关闭，不创建客户端。
- 开发环境可选择 `TRACING_BACKEND=langfuse`，把安全 span 发送到本地 Langfuse。
- 生产环境继续使用 Phoenix/OpenTelemetry，配置会拒绝生产 Langfuse。
- Langfuse 或 Phoenix 关闭时会在应用生命周期结束前 flush；可观测平台不参与营养数值计算和发布判定。
- 餐食、规划、周复盘的图节点，以及模型、营养工具、记忆、图片安全、Checkpoint、保存和归档步骤使用固定中文名称；内部标识保留在 `span.name`。
- 检索 Span 从归一化和数据库查询之前开启，精确匹配、旧目录、混合检索、降级和异常均在其生命周期内；成功结果另有精确的 `latency.ms`。
- 后台保留清理合并为“后台维护 · 数据清理批次摘要”，只记录有实际工作或失败的批次；不把每个检查点、图片或记忆重试导出成独立 Trace，空轮询不导出。
- 合成评测可导入 Dataset：查看每例输入、预期与实际结果，以及 Recall@3、MRR@3 和分母明确的业务准确率；通过与否仍由本地评测器判定。

## 业务背景

一次“我吃了米饭”的请求会经过模型理解、目录检索、营养计算和状态保存。只看最终 HTTP 响应无法判断慢在何处。Trace 把同一次执行里的已埋点步骤组织起来，Observations 列出这些步骤。为避免列表全部显示 `agent.run`，开发 Langfuse 使用固定业务操作名；名称不包含用户输入。

## 整体执行流程

```text
backend/.env
  → Settings 校验开关、后端和密钥
  → FastAPI lifespan 创建一个 TracingRuntime
  → HTTP 上下文与后台资源共享该实例
  → @traced 包围图节点、领域操作和模型调用；Checkpoint 适配器包围存储操作
  → span() 删除白名单外字段，限制业务 Input/Output
  → Langfuse SDK 异步发送到本地 Langfuse
  → 应用关闭时 flush + shutdown
```

## 第一次启动本地 Langfuse

在仓库根目录复制模板：

```bash
cp .env.langfuse.example .env.langfuse
```

用 `openssl rand -base64 32` 分别生成 PostgreSQL、ClickHouse、Redis、MinIO、NextAuth 和 Salt 密钥；用 `openssl rand -hex 32` 生成恰好 64 位十六进制 `LANGFUSE_ENCRYPTION_KEY`。不要提交 `.env.langfuse`。

启动并等待依赖健康：

```bash
docker compose --env-file .env.langfuse -f docker-compose.langfuse.yml up -d --wait
```

打开 `http://127.0.0.1:3001`，注册本地账号，创建 `food-agent-dev` 项目，在 Project Settings → API Keys 创建密钥。把得到的两项写回 `.env.langfuse`：

```dotenv
LANGFUSE_PUBLIC_KEY=pk-lf-实际值
LANGFUSE_SECRET_KEY=sk-lf-实际值
LANGFUSE_BASE_URL=http://127.0.0.1:3001
LANGFUSE_ENVIRONMENT=development
```

## 配置后端开发环境

把相同的三个 SDK 配置写入未提交的 `backend/.env`，再开启追踪：

```dotenv
TRACING_ENABLED=true
TRACING_BACKEND=langfuse
TRACING_HMAC_KEY=使用-openssl-rand-base64-32-生成
TRACING_SERVICE_NAME=food-agent-backend
TRACING_SERVICE_VERSION=local-dev
LANGFUSE_PUBLIC_KEY=pk-lf-实际值
LANGFUSE_SECRET_KEY=sk-lf-实际值
LANGFUSE_BASE_URL=http://127.0.0.1:3001
LANGFUSE_ENVIRONMENT=development
```

后端在宿主机运行时使用 `127.0.0.1:3001`。如果以后把后端也放进 Docker，同一地址会指向后端容器自身，届时必须改为共享网络中的 Langfuse 服务地址。

## 关键代码

- `backend/app/core/config.py::Settings.validate_runtime_boundaries`：缺少密钥时拒绝启动，也拒绝在生产环境选择 Langfuse。
- `backend/app/core/tracing.py::LangfuseTracingRuntime`：创建客户端、过滤属性并管理生命周期。
- `TRACING_SERVICE_NAME` 与 `TRACING_SERVICE_VERSION` 写入 OpenTelemetry Resource；`LANGFUSE_ENVIRONMENT` 写入 Langfuse 的环境字段，支持按服务、版本和环境筛选。
- 开发环境的 Langfuse 会记录经过边界清洗的结构化 Input/Output：`agent.run` 记录命令类型与运行结果，`agent.provider` 记录用户消息、模型结构化输出、Token 和成本，`nutrition.hybrid_search` 记录查询与匹配结果。
- `backend/app/agent/api.py::_execute` 根据流程和命令生成固定的 `operation.name`。`LangfuseTracingRuntime.span` 将其显示为“餐食分析 · 文字输入 / 图片识别 / 补充信息 / 修正结果”或“饮食规划 · 生成餐单 / 调整餐单 / 补充信息”；Phoenix 仍保留 `agent.run` span 名称。已有历史记录不会自动改名。
- 运行根 Observation 的命令摘要与结果统计会同步到 Trace Input/Output，子步骤不会覆盖它们。Langfuse Web 3.x 的 Trace 总览与 Observation 有独立的输入输出字段；仅调用 Observation 的 `update()` 会使总览仍显示 `null`。兼容逻辑封装在 `_LangfuseTracingSpan.update`，使用固定 SDK 4.14 的 `set_trace_io()`；该兼容 API 已被 SDK 标记为弃用，升级 SDK 或服务端时需重新核验。
- `agent.provider`、`agent.vision`、`agent.embedding` 使用 Generation 类型并设置模型名，其他步骤使用 Span。DeepSeek 的 `cost_details` 是美元；Qwen、Embedding 的人民币费用放在 `cost.cny` 与 `cost.currency=CNY` 中，不把人民币数值冒充美元。没有做汇率换算，平台自动估算的美元费用不能替代本地人民币账本。
- `traced` 默认仅记录固定操作名、耗时、闭合决策（如 PASS/ASK/BLOCK）和模型用量，不序列化参数或完整返回值。视觉 Provider 显式传入 `providers/vision/tracing.py` 的两个摘要函数：Input 白名单为 `mime_type`、`width`、`height`、`byte_size`、`prompt_version`、`schema_version`；Output 每项只保留 `food_name`、`estimated_grams`、`confidence`，最多 20 项。不复制图片引用、摘要哈希、请求/项目 ID、烹饪描述、份量线索、完整提示词或模型原始响应。食物名继续清洗邮箱、手机号和 Bearer；包含 URL、文件路径、图片文件名、Base64/长编码串或疑似密钥时隐藏该名称。未知克数保留 `null`，它是视觉估计，不是受控营养计算结果。Embedding 不上传输入文本或向量；周复盘不发送周事实或建议正文。
- 视觉 Input 在调用前写入，失败时仍可检查安全摘要；只有通过 Provider DTO 校验的结果才生成 Output。摘要构造与导出失败不改变业务结果，Phoenix 忽略业务载荷。Fake 和真实 Qwen 使用同一投影规则；Fake 的调用记录仍只保存计量。
- `TracingContextMiddleware` 把当前应用的追踪实例放进请求上下文；FastAPI 同步依赖、`asyncio.to_thread` 和 `SessionWorker` 的上下文复制会继续关联同一调用链，请求结束后清除上下文。后台 Provider 和图片清理资源持有生命周期注入的实例。
- `backend/app/agent/checkpoint_tracing.py::TracedCheckpointSaver` 委托真实 Saver 完成读写、历史迭代和删除，保持原序列化、版本和 interrupt/resume 行为，不上传检查点内容。中断节点会显示“等待用户补充”，恢复执行产生新 Trace；`agent.run` 的业务累计耗时可能含等待时间，不能与本次 Span 延迟混为一谈。
- 补充信息或修正时，`agent/api.py::submit_agent_input` 在解析恢复命令之前开启根 Trace。`agent.input.prepare` 包含预读检查点，后续 `_execute` 复用根步骤；异步请求返回 202 时仅退出 HTTP 上下文，后台任务负责在执行及资源释放后结束 Span。`TraceOperation` 将“离开当前上下文”和“结束计时”分开，避免预读变成孤立 Trace，也避免后台步骤超过根步骤结束时间。
- 两次个人上下文检索用途不同：解析前读取偏好与历史；匹配目录后，按本次计算使用的目录版本更新上下文。营养工具校验数值与营养规则，图节点的“校验报告完整性”检查报告是否齐全；这些步骤保留各自职责，只明确中文名称。
- Langfuse 开始、更新或结束追踪失败时，业务返回和原异常继续保持；SDK 不接收原始业务异常，避免自动导出异常消息中的敏感字段。业务异常只投影为固定失败状态，图中断保持原控制信号。
- `agent/retention.py` 通过 `suppress_tracing()` 仅抑制当前维护任务及其工作线程的细粒度追踪，并在结束后导出计数摘要；并发的正常分析、规划不受影响。摘要的 `latency.ms` 是完整批次耗时，Span 时间线是发布摘要的耗时，两者含义不同。`checkpoint_cleared_revision` 让已清理会话不再反复入选；失败按正常轮询间隔重试，正式业务外键仍引用的运行记录不纳入 30 天删除候选。
- 清洗器限制字符串长度、字段数量和嵌套深度，并自动移除密码、密钥、Authorization、思维链、邮箱、手机号和图片 Base64。生产 Phoenix 仍只导出 allowlist 指标属性，不导出业务 Input/Output。
- `backend/app/main.py::PersistedAgentRuntimeFactory.create`：只创建一个追踪实例并注入 Provider、工具和 Supervisor。
- `backend/app/providers/reasoning/factory.py::create_reasoning_provider`：把共享实例交给 DeepSeek Provider。

`Protocol` 描述客户端必须提供的方法，使单元测试可以传入 Fake 客户端，不访问网络。`contextmanager` 保证 span 在异常时也能正确结束。

主要步骤与代码位置：

| 流程 | 中文步骤举例 | 关键入口 |
| --- | --- | --- |
| 餐食图 | 准备输入、读取个人上下文、图片识别、文字理解、目录与营养、追问、报告 | `agent/graph.py` 的 `_meal_*_node` |
| 规划图 | 读取资料、计算目标、保存资料、组合餐单、校验、追问、调整、完成 | `agent/graph.py` 的 `_planning_*` 节点 |
| 周复盘 | 校验事实、检查额度、调用模型、校验建议、受控重试、完成或停止 | `dashboard/weekly_review_graph.py`；`dashboard/api.py` 注入共享 tracing |
| 模型 | 理解食物与份量、视觉识别、生成检索向量 | `providers/reasoning/deepseek.py`、`providers/vision/qwen.py`、`providers/embedding/dashscope.py` |
| 营养 | 匹配食物目录、计算热量与营养素、校验结果 | `nutrition/service.py`；计算与校验直接在领域服务埋点，也覆盖规划内部调用 |
| 记忆 | 检索偏好、提取明确偏好、创建/修改/删除、处理写入和删除重试 | `retrieval/service.py`、`memory/service.py`、`memory/providers.py` |
| 图片与持久化 | 解码校验及清除元数据、删除临时图片、检查点读写、确认保存、计划归档 | `images/service.py`、`agent/checkpoint_tracing.py`、`records/service.py`、`planning/archive_service.py` |

`ContextVar` 类似“跟随当前异步任务的变量”，用于传递追踪实例，避免并发用户串链。`functools.wraps` 保留原函数签名和异步函数信息，LangGraph 仍按原节点接口执行。Checkpoint 历史查询是异步迭代器，Span 必须包围迭代过程，而不能只计量创建迭代器的时间。

## 验证方法

先在独立 PostgreSQL 测试库运行统一评测，再把已复核的报告导入 Dataset：

```bash
cd backend
uv run python tests/run_pg.py --env-file .env.test.example -- \
  uv run python -m evals.run run --report /tmp/agent-evaluation.json
uv run --env-file ../.env.langfuse python -m evals.run publish \
  --report /tmp/agent-evaluation.json --publish-langfuse --as-dataset
```

执行链路是“本地运行 Agent → 确定性评测器评分 → 校验报告与源码 hash → 创建 Dataset Item → 写入实际结果和 Score → 关联 Run Item → 公开 API 回读覆盖数”。`backend/evals/langfuse_dataset.py` 负责投影与指标，`langfuse_v3.py` 适配固定 3.63 服务端的公开接口。`stable_id()` 用 UUID5 从相同内容生成相同标识，避免重复发布新增 Item/Score；它不证明数据真实。

2026-10-23 新增真实检索链路：人工确认原始标签与目录 hash → 在本地环境按预算捕获 DashScope 文档/查询向量 → 在独立测试 PostgreSQL 的回滚事务中完整发布 24 项参考食物并写入 94 个受控名称的索引 → 用生产检索服务执行查询 → 复用原判定器评分 → 单独导出。`backend/evals/retrieval_contracts.py` 固定目录与标签，`retrieval_capture.py` 控制付费请求与私有采集文件，`retrieval_runtime.py` 校验实际 pgvector float32 内容，`retrieval_run.py` 重新评分和发布。索引构造不读取相关目标标签，避免把答案塞进检索。

三个 Dataset 前缀分别是合成 `food-agent/`、真实文字 `food-agent/real-text/`、真实检索 `food-agent/real-retrieval/`；运行也有各自前缀。真实文字只评估文字解析及之后的工具结果，真实检索只证明这版 24 项参考目录的效果，不代表业务库当前活动索引。报告额外按精确/非精确通道展示样本数和召回率，避免精确别名的成功遮住向量问题；原始向量不上传 Langfuse。私有采集文件 hash 只绑定证据，不能充当专家审核或第三方数字签名。

共享评分器只比较实际存在的入口投影。本轮真实检索只有直接入口，不能把 `flow_semantics` 的 True 解读为两图已测；`scripts/langfuse_eval_display.py` 以单独 hash 澄清显示名称，并在 Output 明确两图未评测，不改标签、断言 ID、状态或分数。2026-10-23 实跑文字 8/8、检索 27/30；30+8 条 Trace 经公开 API 回读和内置浏览器核对，三条业务失败仍保留。完整后端 1128 项与新增展示测试 1 项通过，范围与费用见[运行证据](../verification/2026-10-23-real-evaluation.json)。

Langfuse Datasets 的 Items 页显示合成输入、预期和判定标准，Runs 页显示版本与聚合指标，进入 Run 可逐例查看实际结果。Score 只保留中文核心数值指标：召回率@3、倒数排名均值@3 各统计 20 条有正向标签的检索用例；检索决策正确率统计 30 条；食物与克数准确率、营养总量准确率各统计 20 条；用例通过率统计 63 条。逐项断言放在 Output 的 `evaluation.checks`，失败原因放在 `failures`，能核实的预期与实际值一并展示；原运行器未保留的细节明确标注，不补造根因。该投影位于 `backend/evals/langfuse_results.py`，不参与重新判断业务对错。完整定义、发布边界和命令见 [评测说明](../../backend/evals/README.md#langfuse)。当前没有穷尽相关性标签，不计算 Precision@3；Fake 回归分数不代表真实模型能力。镜像 Trace 的时间和费用也不是原 Agent 运行的时间和费用。

2026-10-22 已实际导入并在本地页面确认 63 条 Item/Run Item、六项数值分数均为 1.0。发布器/评测协议测试 39 项通过；没有执行真实模型采集或独立人工审核。

然后启动后端并完成一次真实文字餐食分析，在 Langfuse Tracing 页面应看到“餐食分析 · 文字输入”，展开后可检查“模型理解 · 识别食物与份量”和“营养检索 · 匹配食物目录”。Trace Input 应包含 `operation` 与 `kind`，Output 应包含状态、模型/工具调用次数和耗时；图片、补充信息、修正和餐单操作应显示各自名称。开发环境允许显示经过边界清洗的餐食文字与模型 JSON；页面中不应出现邮箱、手机号、图片 Base64、密钥、Authorization 或思维链。

离线合同测试：

```bash
cd backend
uv run pytest tests/unit/test_langfuse_export.py \
  tests/unit/test_agent_trace_operations.py \
  tests/unit/test_input_trace_lifecycle.py \
  tests/unit/test_vision_trace_payloads.py \
  tests/unit/test_tracing_coverage.py \
  tests/unit/test_runtime_foundation.py \
  tests/test_reasoning_provider.py -q
```

`test_agent_trace_operations.py` 覆盖中文名称和摘要；`test_tracing_coverage.py` 另外覆盖查询开始前埋点、完整耗时、异常路径、并发/线程隔离、原生中断与恢复、检查点删除、币种，以及图片/向量/周事实不外传。测试使用 Fake Langfuse 和 Fake Provider；实际页面与真实外部服务验收必须单独记录。

2026-10-21 最终通过后端定向测试 480 项、真实 PostgreSQL 集成测试 33 项、Playwright 11 项，以及 Ruff、mypy 和前端静态检查。真实浏览器验证了追问恢复、保存、餐单生成归档及合成图上传；精确检索时间线约 0.58 秒，`latency.ms=581`，图片链路包含独立视觉/向量模型与 CNY 指标。执行命令、测试准备修正、初次失败、测试数据和未验证的真实云服务边界见[本次验收记录](../verification/2026-10-21-langfuse-coverage.md)。不能将合成图测试用于声明模型识别准确率。

同日随后修复后台重复清理与 Trace 刷屏：定向测试 488 项、PostgreSQL 35 项、Playwright 9 项通过，另验证 0033 迁移往返；真实浏览器确认正常分析和规划，以及 204 条审计清理合并为一条计数摘要。原问题、持久化标记、保留正式业务来源、完整批次计时与历史记录边界见[后台清理批次验收](../verification/2026-10-21-retention-tracing-batch.md)。

同日进一步修复补充信息与修正操作的预读检查点脱离根 Trace，并区分上下文检索和校验名称。同步/异步恢复、后台异常与取消、无效输入和真实浏览器追踪核对见[输入追踪生命周期验收](../verification/2026-10-21-input-trace-lifecycle.md)。

2026-10-22 增加视觉识别安全 Input/Output 摘要。字段白名单、脱敏及故障隔离测试、真实图片上传和 Langfuse 页面结果见[视觉追踪摘要验收](../verification/2026-10-22-vision-trace-payloads.md)。

常见错误：未设置 `LANGFUSE_BASE_URL` 会连接 SDK 默认云地址；只把变量传给 Docker Compose 不会让 FastAPI 读取到它们；宿主机与容器中的 `127.0.0.1` 指向不同运行环境。

## 理解检查

1. 为什么 `LANGFUSE_SECRET_KEY` 和数据库密码不能写进 `.env.example`？
2. 为什么业务代码只能传明确的结构化调试字段，不能直接上传完整请求对象？
3. 为什么 FastAPI 生命周期内只创建一个 Langfuse 客户端？

最短阅读顺序：`backend/.env.example` → `backend/app/core/config.py` → `backend/app/core/tracing.py` → `backend/app/main.py`。

![alt text](image.png)
