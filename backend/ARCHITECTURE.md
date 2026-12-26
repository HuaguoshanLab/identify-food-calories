# 后端架构

## 目标

`backend/` 是一个 FastAPI 模块化单体。代码按**业务能力**组织。每个业务模块在自己的目录内保持 API、应用服务、持久化 Port/Adapter、ORM 和运行时 Schema 的物理边界。

```text
HTTP request
  → app/<domain>/api.py
  → app/<domain>/service.py
  → app/<domain>/ports.py
  → app/<domain>/repository.py
  → app/<domain>/models.py → PostgreSQL

Agent graph → agent/tools.py → 营养校验、个人上下文、偏好与规划服务
Provider SDK → app/providers/<kind>/（DTO + Port + Factory + Adapter）
```

[app/main.py](app/main.py) 只负责应用工厂、路由注册、生命周期和运行时资源装配；它不是业务模块。`app/core/` 只放跨模块基础设施，绝不吸收业务规则。

Agent 请求和后台执行通过 `agent/api.py` 的 `_service_scope` 各自拥有独立 Session；`SessionWorker` 将其创建、同步账本操作和关闭串行放在同一工作线程。图的异步 Provider/Checkpointer 调用留在事件循环；领域工具自身创建的 Session 仍在工具工作线程内关闭。取消请求需等待已经开始的同步操作完成，不能一边查询一边关闭 Session。

运行追踪由 `core/tracing.py` 提供请求/任务上下文及默认无载荷的装饰器，图节点与领域操作只调用此窄基础设施接口。需要业务摘要时必须由所属模块提供显式字段投影；视觉摘要在 `providers/vision/tracing.py` 定义，核心追踪层不依赖 Provider DTO，也不自动序列化参数或返回值。`agent/checkpoint_tracing.py` 在应用装配时包装真实 Checkpointer，委托原读写、版本和序列化，不让图层访问数据库或导出图状态；追踪故障不能替换业务结果或中断信号。

补充输入的根追踪在解析恢复命令之前开始，预读检查点归入 `agent.input.prepare`。异步分发通过 `TraceOperation` 移交 Span 的结束责任：HTTP 任务在自身上下文退出，Supervisor 持有的任务在执行及资源释放后结束根 Span；不得跨任务退出同一个 SDK 上下文管理器，也不得额外建立第二个 `agent.run`。

后台保留 Worker 在自身任务上下文抑制细粒度追踪，结束后仅导出有工作或失败的批次摘要；正常请求保持原追踪层级。清理完成版本属于 AgentThread ledger，Service 在检查点删除成功后提交；Repository 的保留候选和唤醒时间排除已完成版本，并仅通过跨域业务外键的存在性投影保留仍被引用的审计记录。

[后台服务](app/admin/README.md)组合权限、运行策略与审计查询，事务和鉴权由 `service_base.py` 共享。

## 当前模块与责任

| 位置 | 责任 | 新代码落点 |
|---|---|---|
| `app/main.py` | FastAPI 工厂、router 注册、Agent 生命周期装配 | 新模块 router 只在这里注册；不写业务逻辑。 |
| `app/core/` | Settings、数据库 Session/Engine、tracing、统一安全日志与请求上下文 | 无业务语义的运行基础设施；不放领域 DTO、Service 或模型。日志不承担业务存储或管理员审计职责。 |
| `app/auth/` | 注册、登录、会话、JWT、认证 Principal | 认证协议、Cookie、密码/Token 安全原语，以及所有受保护资源路由共用的 `AuthenticatedPrincipal`。 |
| `app/accounts/` | 密码恢复 | 账户恢复用例；邮件经 `notifications` Port，不复制 auth 登录代码。 |
| `app/admin/` | 后端 RBAC、审计、CLI 提升 | 管理员授权与审计；不放管理前端。 |
| [Agent](app/agent/README.md) | 餐食分析和规划运行账本、图状态、工具、SSE 与保留清理 | Graph、线程/运行账本和 Agent HTTP 合同；不把营养计算或 Provider SDK 写入这里。 |
| [营养](app/nutrition/README.md) | 整份估算校验、份量交叉检查、快照换算 | 计算规则归属 `estimates.py` 和 `household.py`，不请求模型。 |
| [饮食规划](app/planning/README.md) | 个人资料、目标、约束、餐单存档和版本 | 生成与调整由图编排，存档由领域服务维护。 |
| [看板](app/dashboard/README.md) | 统计时区、正式记录汇总和周复盘 | 后端先计算事实，周复盘使用非持久化图。 |
| `app/images/` | 图片安全解码和私有临时引用 | 唯一可接触原始图片 bytes 的模块。 |
| `app/providers/` | DeepSeek/Qwen 等外部模型 Port、DTO、Factory、Fake | 新模型或供应商适配器；不得导入业务 Service、ORM 或 FastAPI 路由。 |
| `app/records/` | 用户确认后的餐食快照 | 记录确认、读取、修改与删除；不是 Agent State。 |
| `app/memory/` | 长期偏好授权账本、outbox 与 Mem0 adapter | 偏好 CRUD、direct write 和删除/写入重试；外部 ID 不进入 HTTP DTO。 |
| `app/retrieval/` | 用户上下文检索 | tenant-filtered 的安全摘要与来源标签；不返回 embedding 或 score。 |
| `app/notifications/` | 邮件传输 Port 与 SMTP adapter | 新的通知通道适配器；不放认证或恢复业务规则。 |
| `migrations/` | Alembic schema 演进 | 每次持久化 schema 变更都在此新增 revision，禁止 `create_all()`。 |
| `scripts/` | 受保护的初始化和运维入口 | 只编排已有公开接口，不承载领域逻辑。 |
| `evals/` | 无真实用户数据的冻结 Agent 评测与发布证据 | 新评测数据、离线验证和授权 runner。 |
| `tests/` | 分层测试证据 | unit/service、integration/PostgreSQL、HTTP 合约分别归位。 |

## 依赖规则

默认允许方向：

```text
api.py → service.py → ports.py
repository.py → ports.py + models.py + SQLAlchemy
service.py → ports.py + schemas.py + security.py
models.py → SQLAlchemy + 共享 Base
graph.py → state.py + tools.py + Provider Port/DTO
tools.py → 已批准的领域 Service（不接触 Repository）
providers/* → core/config.py、自己的 DTO/Port、已验证图片引用
```

硬规则：

1. 业务 API 不得导入其他业务模块的 `api.py`。受保护资源路由统一使用 `auth.api.AuthenticatedPrincipal`；禁止再从 `agent.api` 借认证类型。
2. API 只翻译 HTTP、装配依赖和映射错误；禁止在路由中写 SQLAlchemy 查询、事务、领域判断或 LangGraph 调度。
3. Service 只能通过自己的 Port 访问持久化；Repository 只能 `flush`，事务提交/回滚由 Service 或 API 装配的边界拥有。
4. 跨模块协作必须使用窄 Service/Port/安全 DTO。仅共享 `Base`、角色枚举和已声明的外键/投影 ORM 类型时，才能直接导入其他模块的模型；原因必须写入双方 README。
5. Schema、ORM Model、Provider DTO 和 Graph State 禁止复用或互相导入。HTTP 输入输出在 `schemas.py`，供应商负载在 `providers/*/dto.py`，短期图状态在 `agent/state.py`。
6. Agent 图只经 `agent/tools.py` 调用确定性营养和安全上下文能力；不得访问 SQLAlchemy、Repository 或 Provider SDK。图片 bytes 只可在 `images/` 出现。
7. 不新建全局 `services/`、`repositories/`、`models/`、`utils/` 或 `schemas/` 目录。代码先归属一个业务模块；真正跨业务且无领域语义的能力才进入 `core/`，并须有明确所有者。

## 新代码落点

| 需求 | 应写位置 | 必须同步完成 |
|---|---|---|
| 新增某领域 HTTP endpoint | `app/<domain>/api.py` + `schemas.py` | 调用 Service；若为新 router，在 `main.py` 注册；写 HTTPX 合约测试。 |
| 新增业务用例或事务 | `app/<domain>/service.py` | 定义/扩展 Port，使用 fake repository 写 Service 单测。 |
| 新增表、列、索引、约束 | `<domain>/models.py` + `migrations/versions/` | 新增并审查 Alembic migration，补真实 PostgreSQL 集成测试。 |
| 新增 SQL 查询或持久化操作 | `app/<domain>/repository.py` | 先扩展 `ports.py`，必须 tenant-filter，Repository 不提交事务。 |
| 新增 API 输入/输出 | `app/<domain>/schemas.py` | Pydantic 运行时校验，禁止泄露摘要、Token、外部 ID、embedding 或 Provider 原文。 |
| 新增模型供应商 | `app/providers/<kind>/` | 分开 DTO、Port、Fake、Factory、Adapter；测试不能调用真实网络。 |
| 新增确定性营养能力 | [estimates.py](app/nutrition/estimates.py) 与 [household.py](app/nutrition/household.py) | 通过 `agent/tools.py` 暴露给图，明确区分模型提供的估算、工具校验和后端计算。 |
| 新增图节点或 State | `app/agent/graph.py` / `state.py` | 强制运行时校验、循环/工具/超时/成本终止条件和 Fake Provider 测试。 |
| 新增脚本或评测 | `scripts/` 或 `evals/` | 不能绕过数据库 guard，不能读取或写出密钥、原始用户数据。 |

## 变更门禁

新建业务模块根目录时增加说明职责和非显然边界的 README；常规子目录和普通文件增删不连锁维护索引。新增业务能力遵守 `API → Application/Service → Repository → Model`，并补范围匹配的单测、PostgreSQL 集成测试与公开 API 合约测试。完整命令和测试数据库隔离规则见[后端手册](README.md)。
