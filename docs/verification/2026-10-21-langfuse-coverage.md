# Langfuse 完整追踪与检索耗时验收

日期：2026-10-21。范围：追踪覆盖、中文步骤、运行隔离、检索计时及公开页面回归；不评估真实模型识别准确率。

## 实现边界

- 餐食、规划、周复盘图节点，以及 Qwen、查询/目录 Embedding、营养计算与校验、记忆与副本同步、图片安全、Checkpoint、餐食保存与计划归档均有固定中文步骤名。
- 原始标识在 `span.name`；埋点版本使用 `tracing.version=runtime-tracing.v2`，与营养工具的 `tool.version=nutrition-tools-v1` 分开。
- 检索从归一化及首个数据库查询前开启，精确匹配、旧目录、混合检索、降级和异常均在 Span 内。成功路径另记录 `latency.ms`。
- 请求上下文在结束时清理，工作线程复制上下文；后台 Provider 和图片资源持有生命周期追踪实例。图片安全、保存和后台存储操作可能形成独立 Trace，并非全部属于某一次 `agent.run`。
- 新增埋点不序列化原图、图片引用、向量、健康档案、偏好原文或完整图状态。周复盘的事实和建议正文也不写入追踪。
- Qwen、Embedding 记录 Token 与人民币 `cost.cny`、`cost.currency=CNY`；不把人民币金额填入美元 `cost_details`，未引入汇率换算。
- SDK 不接收原业务异常；只投影固定失败/中断状态。追踪开始、更新或结束失败不能替换业务结果或原异常。原生图中断、重开检查点、恢复和删除保持原语义。
- 不增加数据库迁移、Provider 请求次数或业务重试；回滚可撤回本次埋点及装配代码，不需要回滚数据结构。

## 自动验证结果

| 验证 | 最终结果 |
| --- | --- |
| 后端定向单元、服务、API 与图测试 | 480 项通过 |
| 独立 PostgreSQL 集成测试 | 33 项通过，最终整组重跑耗时约 77 秒 |
| Playwright 餐食、图片、偏好编辑与删除 | 7 项通过 |
| Playwright 餐单生成、归档与调整 | 2 项通过 |
| Playwright 偏好拆分与低覆盖周复盘 | 2 项通过 |
| 后端 Ruff / mypy | 通过 |
| 前端 TypeScript / ESLint | 通过；ESLint 有一项既有 React Hook Form 编译兼容性警告，未修改规则 |
| 用户前端、管理前端生产构建 | Playwright 启动时均通过 |

后端定向命令：在 `backend/` 执行：

```bash
.venv/bin/python -m pytest \
  tests/unit/test_tracing_coverage.py tests/unit/test_agent_trace_operations.py \
  tests/unit/test_runtime_foundation.py tests/unit/test_hybrid_food_search.py \
  tests/test_reasoning_provider.py tests/test_qwen_vision_provider.py \
  tests/unit/test_embedding_provider.py tests/unit/test_image_safety.py \
  tests/unit/test_agent_memory_context.py tests/unit/test_diet_planning_graph.py \
  tests/unit/test_meal_record_api.py tests/unit/test_weekly_review_api.py \
  tests/unit/test_memory_api.py tests/memory tests/planning tests/dashboard \
  tests/records tests/providers -q
.venv/bin/ruff check app tests/unit/test_tracing_coverage.py \
  tests/unit/test_runtime_foundation.py tests/unit/test_hybrid_food_search.py
.venv/bin/mypy app
```

PostgreSQL 使用现有 guard 和 `.env.test.example`，执行以下十个文件；没有修改 guard、阈值或断言来使测试通过：

```bash
NO_PROXY=127.0.0.1,localhost,::1 .venv/bin/python tests/run_pg.py \
  --env-file .env.test.example -- .venv/bin/python -m pytest \
  tests/integration/test_agent_checkpoint.py \
  tests/integration/test_agent_vertical.py \
  tests/integration/test_agent_multimodal.py \
  tests/integration/test_diet_planning_agent_api.py \
  tests/integration/test_meal_records.py \
  tests/integration/test_agent_retention.py \
  tests/integration/test_memory_deletion_chain.py \
  tests/integration/test_direct_memory_public_api.py \
  tests/integration/test_catalog_embedding_jobs.py \
  tests/integration/test_weekly_review_cache_repository.py -q
```

Playwright 在 `frontend/` 执行三次，每次由现有脚本初始化独立测试库并自行关闭服务：

```bash
NO_PROXY=127.0.0.1,localhost,::1 LANGFUSE_ENVIRONMENT=test \
  E2E_FRONTEND_PORT=5198 E2E_BACKEND_PORT=8017 E2E_RECORDS_ADMIN_FRONTEND_PORT=5199 \
  npm run test:e2e -- agent.spec.ts
# 使用相同环境变量分别运行：
npm run test:e2e -- plans.spec.ts
npm run test:e2e -- memory-preferences.spec.ts records-weekly-review.spec.ts
```

初次合并运行暴露了既有测试准备和定位问题：Fake Provider 同样需要启用运行配置，报告/追问区域的旧标题已调整，编辑偏好前还需要等待初始值加载。用例通过真实注册、验证码、登录及已审计管理员 CLI 准备测试策略；页面定位更新后仍严格验证 100g/130.0 kcal、150g/195.0 kcal、三大营养素、权限隔离、幂等、修改和删除。餐食与餐单各自单独初始化测试库，避免各自的“首个管理员”准备冲突。

初次运行也出现过邮件服务 502、测试库表被重置，以及索引发布合同失败。未跳过相关集成测试，最终完整整组重跑 33 项均通过；最终结果不代表初跑从未失败。

## 真实浏览器验证

产品页面复用 Chrome 已有登录态；Langfuse 使用 Codex 内置浏览器核对，另留存 Chrome 详情截图。操作走实际产品页面和公开 API，没有用直接写数据库、伪造 Token 或调用内部函数代替页面验证。

| 页面与路径 | 输入/操作 | 观察结果 |
| --- | --- | --- |
| `http://127.0.0.1:5178/app/analyze` | 输入“米饭”，随后补充 100 克 | 先追问，恢复后得到 130.0 kcal 报告；对应 Trace 中有图节点、Checkpoint、目录检索、计算、校验和个人上下文 |
| 同一分析页面 | 确认并保存 | 页面显示“已保存”，Langfuse 出现“餐食记录 · 确认并保存” |
| `http://127.0.0.1:5178/app/plans` | 复核现有资料并重新生成 | 生成早餐/午餐/晚餐并自动归档为第 3 版，原第 2 版仍在历史 |
| 图片分析页面 | 通过文件选择器上传本地生成的 512×512 合成测试图 | Qwen 返回食物候选，进入确认流程；触发独立视觉与向量模型步骤，未将该结果保存为餐食 |
| `http://127.0.0.1:3001` | 展开补充信息与图片 Trace | 中文步骤、真实耗时、模型名、Token 和 CNY 指标可见 |

本次核对的追踪：

- 补充信息 Trace：`72fc95cc0ba17b9e451ee10c5dc2950f`。精确检索时间线约 0.58 秒，Metadata 的 `latency.ms=581`，并包含独立的计算、校验和状态存储步骤。
- 图片 Trace：`0e1bfdda5d7b7b13c79e017543ba48b7`。`qwen3-vl-plus` 记录输入 424、输出 46、总计 470 Token；`cost.currency=CNY`、`cost.cny=0.000884`，Input/Output 为 null。向量步骤记录 3 个输入 Token，时间线约 0.33 秒。
- 合成图被识别为“米酒”并进入候选确认；这只证明调用及追踪链路工作，不能作为识别准确率通过的证据。

页面验收产生一条 100g 米饭测试记录（`27259ef2-f8eb-4195-bdc6-b71fee79c52b`），以及今日餐单的新版本；没有自动删除这些业务数据。

## 未验证部分

- 真实 Mem0 云端读写/删除/故障重试没有现场验证；对应 Adapter 使用 Mock SDK 测试，公开流程使用 Fake 副本验证。
- 高覆盖周复盘的真实付费模型建议没有做浏览器验收；图、DTO、安全校验、Provider 用量及不外传周事实由 Fake Provider/MockTransport 测试覆盖。
- 目录批量向量化有实际 Adapter 与任务集成测试，未另行启动大批量付费索引构建。
- 未执行整个仓库的全部测试、性能压测或生产部署；没有据此声明识别、规划或召回指标。
