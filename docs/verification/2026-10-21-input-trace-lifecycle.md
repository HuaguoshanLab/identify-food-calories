# 补充输入追踪生命周期验收（2026-10-21）

## 问题与修复

餐食追问恢复、完成后修正，以及规划补充输入，会先通过 `AgentService.resume_payload_for_text` 读取检查点，随后才在 `_execute` 开启 `agent.run`。因此预读成为独立的“状态存储 · 读取检查点”Trace，不能从业务 Trace 看全执行链。

修复前使用真实 LangGraph、InMemorySaver 和内存 OTel exporter 复现：同步/异步 × 补充/修正的四个回归用例均发现两条根 Trace，第一条是 `checkpoint.read`。修复后四条路径均只有一个 `agent.run` 根节点和一个 Trace ID，全部子步骤在根时间范围内。

- `agent/api.py::submit_agent_input` 在预读前开启业务根追踪，增加中文步骤“输入处理 · 解析补充信息与读取检查点”；`_execute` 复用这个根步骤。
- `core/tracing.py::TraceOperation` 使用 SDK 的 `end_on_exit=False`。HTTP 任务在原任务内退出 SDK 上下文；分发成功后，Supervisor 持有的后台任务负责结束 Span。执行、资源释放或后台 Session 建立失败，以及任务取消，都结束根追踪；重复租约不覆盖原执行结果。
- 无效重量仍在创建运行/领取租约之前拒绝，返回 422；追踪仅记录固定状态，无用户输入或原始异常消息。规划的幂等命令预检查保持原位置。
- 上下文步骤明确为“解析前读取偏好与历史”和“目录匹配后更新上下文”；图层改名“校验报告完整性”，营养领域保留“校验营养结果”。没有删除必要的读取或校验。

本轮不改状态机、数据库、模型调用和业务预算。回滚仅需恢复输入入口及追踪适配器的改动，不涉及迁移；旧历史独立 Trace 不重写。

## 自动验证

- 后端定向测试 **503 项通过**（两项既有 Starlette 422 弃用警告）。沿用前两轮覆盖清单，加入 `tests/unit/test_input_trace_lifecycle.py`。新增覆盖同步与异步恢复/修正、202 后根步骤仍存活、父子时间范围、无效输入、后台作用域失败、执行失败、重复租约、取消、Langfuse 显式结束一次及中文名称。
- 真实 PostgreSQL 十文件 **35 项通过**，97.29 秒。通过 `tests/run_pg.py --env-file .env.test.example` 运行，覆盖原生检查点、餐食、图片、规划、记录、保留清理和相关依赖。
- 追加启动集成测试 **4 项通过**（8.29 秒），确认共享追踪实例、检索指标和生命周期关闭。首次其中一项失败，因为测试替身仅记录创建属性、返回 `None`，没有实现完成时的 `update()`；已按真实接口补齐替身，原指标与隐私断言保持不变。
- Playwright `agent.spec.ts` **7 项通过**（29.6 秒）；`plans.spec.ts` 最终 **2 项通过**（41.2 秒）。各文件独立启动测试服务，端口分别为前端 5198、后端 8017、管理前端 5199。
- 规划首次执行为 1 通过、1 失败：服务端已保存第 2 版，页面未显示“已更新午餐，其余餐次保持不变”。只读核对测试库确认两版午餐不同、第二版有 `changed_slots=[lunch]`，早晚餐未变。未修改前端、测试或断言，重跑原文件后全部通过；首次提示缺失的原因尚未确认，不能据此宣称规划页面不存在竞态。
- Ruff、mypy（144 个源文件）通过；`git diff --check` 通过。没有跳过测试、放宽断言或改变评测阈值。

后端定向命令在此前清单上新增该生命周期文件；PostgreSQL 十文件清单见[后台清理批次验收](2026-10-21-retention-tracing-batch.md)。Playwright 命令：

```bash
cd frontend
NO_PROXY=127.0.0.1,localhost,::1 LANGFUSE_ENVIRONMENT=test \
E2E_FRONTEND_PORT=5198 E2E_BACKEND_PORT=8017 \
E2E_RECORDS_ADMIN_FRONTEND_PORT=5199 npm run test:e2e -- agent.spec.ts
# 独立启动同样环境，执行 plans.spec.ts；不要与会重建测试 schema 的 PostgreSQL 测试并行。
```

## 真实浏览器与 Langfuse 核对

使用 Codex 浏览器操作开发产品页面及公开 API，没有通过数据库写入、伪造 token 或内部函数代替交互。

`http://127.0.0.1:5178/app/analyze`：输入“米饭”触发克数追问 → 补充 100 克得到 130.0 kcal → 输入“米饭改为 150 克”得到 195.0 kcal。会话为 `1a9e0f8a-69d4-4cf0-9d1f-1cdc2c97b8aa`，本轮未确认保存为餐食记录。

Langfuse 公开 API 返回的三条业务 Trace 与页面逐一核对：

| 操作 | Trace ID | Observations |
| --- | --- | ---: |
| 文字输入、等待克数 | `2fc11eceb1ac10b0106f42e658e27ec1` | 29 |
| 补充信息、完成分析 | `06c92349808a4d8bbfe2ee8f98692485` | 23 |
| 修正结果、重新计算 | `390dec92af5eda3aa5053fcf58075b43` | 28 |

三条均只有一个根 Observation；重复 ID、完全重复步骤、悬空父节点、错误 Trace ID、子步骤超出父时间范围均为 **0**。相同时间段没有新生成独立根 `checkpoint.read` Trace。补充和修正各包含一个 `agent.input.prepare`；它下面的预读与执行时检查点读写均归属业务 Trace。

真实 Langfuse 页面显示补充操作总延迟约 0.27 秒，输入处理在根下面，目录检索约 0.04 秒，目录后上下文、营养计算、营养校验、报告完整性校验分别可见。Output 的累计业务 `elapsed_ms=19287` 含追问等待，不等于本次 Trace 的 0.27 秒。

证据：`/private/tmp/input-trace-browser-audit.json` 只保存安全的 ID、名称、父节点和计数；`/private/tmp/input-trace-langfuse-fixed.png` 为 Langfuse 树截图，`/private/tmp/input-trace-correction-report.png` 为 150 克修正报告截图。未现场验证进程被强制终止时的未完成追踪，也未执行生产压测或整个仓库全部测试。

## 提交前隔离核验

工作区还有评测目录迁移、Qwen 配置/异常处理和图片重试等其他任务改动。本次按文件及差异片段暂存 Langfuse 相关内容，并导出完整暂存快照独立验证：后端同一覆盖清单 **501 项通过**、Ruff 与 mypy 通过；餐食 Playwright **6 项通过**（24.4 秒）。数量差异来自未纳入本提交的两项 Qwen 用例和一项图片重试用例。其他任务改动留在原工作区。
