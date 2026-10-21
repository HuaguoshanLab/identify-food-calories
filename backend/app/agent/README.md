# Agent Runtime

## 职责

`agent/` 保存 Agent 的权威业务 ledger、JSON-safe Graph State、领域工具适配器、公开 HTTP 合同和图运行时合同。业务表负责用户归属、幂等、事件和租约；LangGraph Checkpointer 只保存短期 State，不能替代 ledger。

## 允许依赖

- 可依赖 Pydantic、LangGraph 类型、已批准的 Provider Port，以及下游领域 Service 的窄 Port。
- `graph.py` 只能依赖 `tools.py` 的 adapter 和 State；禁止导入 SQLAlchemy、`models.py` 或 `repository.py`。
- `service.py` 只依赖自己的 ledger Port 和 planning 的 completion-writer Port；Repository 只依赖 SQLAlchemy Model 并且只能 flush，不能 commit 或决定 HTTP/Graph 语义。
- 保留清理的 Repository 仅对 records 的 `MealRecord`、planning 的 `PlanningCompletionProjection`、dashboard 的 `WeeklyReviewResult` 做外键存在性检查，保留仍被正式业务引用的运行记录；不读取餐食、资料或建议正文。

检查点清理在 `agent_threads.checkpoint_cleared_revision` 持久化完成版本，候选选择与下次唤醒使用同一条件。删除前锁行并复核版本，Saver 成功后才在同一事务删除事件和写完成标记；新命令增加 revision 后会重新进入保留周期。失败按正常轮询间隔重试，禁止零等待循环。后台批次抑制细粒度追踪，只为有工作或失败的批次导出“后台维护 · 数据清理批次摘要”；空轮询不导出，指标只含数量、状态和完整批次耗时。

## 文件索引

| 文件 | 职责 |
|---|---|
| `__init__.py` | Python 包标识 |
| `models.py` | thread/run/event/invocation/lease/deletion-intent，以及图片/视觉调用最小 metadata 的权威 ledger ORM |
| `ports.py` | Agent Service 的持久化 Protocol |
| `repository.py` | flush-only SQLAlchemy Agent ledger adapter |
| `service.py` | 所有权、命令幂等、事件、调用、图片/视觉 invocation、validated planning completion projection 与 D-18 期限选择事务边界 |
| `retention.py` | FastAPI lifespan 驱动的 PostgreSQL advisory-lease 保留 Worker；按最早图片过期、7d/30d/删除期限唤醒，并处理记忆删除 outbox 的安全计数 |
| `state.py` | 版本化、受限、JSON-safe 的 MealAgentState 与独立 DietPlanningState；非精确餐食/规划确认只保存 ID、目录版本和允许的说明投影，恢复时必须权威复读。 |
| `weight.py` | 独立用户重量命令解析；完整识别受支持单位，Decimal 换算克数后校验范围，不推断营养或模糊份量。 |
| `tools.py` | Graph 到确定性 Nutrition/Planning Service、显式偏好捕获及安全个人上下文检索的唯一工具适配器。 |
| `graph.py` | 主图路由、受限餐食/规划子图、同构的候选 ASK/resume 语义、槽位局部替换和 FastAPI lifespan runtime 合同。 |
| `supervisor.py` | 领取 PostgreSQL run lease，并在同一生命周期启动/停止 retention 与单个 catalog embedding Worker；工作租约仍由 PostgreSQL 协调。 |
| `schemas.py` | 与 ORM、Graph State、Provider DTO 分离的公开 Agent HTTP 请求/响应 schema |
| `api.py` | Bearer-protected Agent operation 的稳定 OpenAPI 合同；认证 Principal 由 `auth.api` 统一提供。包含 owned planning same-thread adjustment、图片上传、受限解码与幂等 Vision 路径；快照只含安全 recovery code，删除操作持久化 D-18 intent 后唤醒 lifecycle Worker。 |

- 完成的饮食规划通过 planning 的 `PlanArchiveWriter` 与独立 `PlanArchiveWrite` DTO 写正式存档；AgentService 统一提交运行完成状态与存档。planning Repository 只读本模块线程/事件是否可恢复，不把临时存储当作长期餐单权威。
