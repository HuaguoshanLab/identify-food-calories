# Backend

## 职责

`backend/` 是 Python 3.12+ FastAPI 模块化单体，负责 HTTP API、应用服务、持久化、安全边界以及后续 Agent 编排。它不包含 React 页面，也不允许模型编排层绕过领域服务直接访问数据库。

## 允许依赖

- FastAPI、Pydantic Settings、SQLAlchemy 2、Alembic、Psycopg 3。
- PostgreSQL/pgvector 是权威持久化与后续语义检索基础；测试禁止回退到 SQLite。
- 邮件通过可替换 Provider 发送，本地只连接 Mailpit，不需要云凭据。
- 依赖方向固定为 API → Application/Service → Repository → Model。

## 本地运行

先从仓库根目录启动依赖：`docker compose up -d --wait postgres postgres-test mailpit`。以下命令在 `backend/` 目录执行，要求已安装 uv；已有 `.env` 时保留原配置。

```bash
[ -f .env ] || cp .env.example .env
uv python install 3.12
uv sync --extra dev --locked
```

先按下方说明编辑 `.env`，再继续：

```bash
uv run python -m app.core.provision --expected-database food_agent_dev
uv run python -m app.core.run
```

运行后可访问 `http://127.0.0.1:8000/api/v1/health`；部署就绪探针使用 `http://127.0.0.1:8000/api/v1/ready`，它检查 Agent 运行时、Alembic 当前版本、Checkpointer 迁移版本及必要表列。缺表或版本不匹配返回 503，探针不自动建表。用户 H5 由 `frontend` 的 5178 端口代理公开 `/api/v1`；独立后台由 `admin-frontend` 的 5179 端口代理公开 `/api/v1/admin/*` 以及登录必要的公开认证路径。不要将两个 SPA 的端口、开发代理或管理员 access token 当作生产授权边界。

迁移 0036 删除目录数据，先备份。个人记录保留。注册仅需邮箱和密码，密码恢复才发验证码。

### 部署初始化与就绪

在已配置目标环境的 `backend/` 执行 `uv run python -m app.core.provision --expected-database <目标数据库名>`。该命令先核对数据库名，再执行 Alembic 与原生 Checkpointer setup；可重复运行，不 reset 业务数据。`APP_ENV=test` 仍必须通过测试数据库 guard。初始化账号应有 DDL 权限，应用启动与探针不承担迁移职责。

根目录 `docker-compose.app.yml` 的 migrate 服务执行上述完整初始化，backend 等待其成功后启动。迁移部分成功、Checkpointer 初始化失败时，修复配置后重跑 migrate，不能绕过失败启动服务。就绪检查不调用真实模型。

### 运行日志与查询

后端使用 Python 标准日志库，统一输出到标准输出；本地在启动终端查询，不自动保存文件。`.env` 可设置 `LOG_LEVEL=INFO`（可选 DEBUG/WARNING/ERROR/CRITICAL）和 `LOG_FORMAT=text`（可选 json）。第三方默认 WARNING；非结构化消息原文不会输出。需要开发自动重载时使用 `uv run python -m app.core.run --reload`，不要绕过该入口启用原始 Uvicorn 访问日志。

每次 HTTP 请求返回服务端生成的 `X-Request-ID`；已有错误响应的 `error.request_id` 与其一致。浏览器网络面板查看响应头，在终端按编号搜索 `http_complete`，再查看相同编号的 Agent、工具和模型事件。`execution_id` 仅关联本次 Agent 执行，恢复追问会生成新编号，不保证跨请求或跨重启关联。SSE 耗时包含整个连接持续时间。

常用事件：`http_failed`、`agent_start/complete/failed`、`tool_start/complete/failed`、`planning_search`、`planning_validation`、`deepseek_call_complete`、`qwen_vision_complete`。模型指标中的 cost 由 Provider 已有价格快照计算；DeepSeek 为 USD、Qwen 为 CNY。日志不记录饮食和身体资料、用户身份、请求/响应正文、查询参数、密钥或完整模型思维链。异常只保留类型与不含源代码/局部变量的堆栈位置。

开发依赖使用根 `docker-compose.yml`；应用容器日志使用 `docker compose -f docker-compose.app.yml logs backend`。Docker 镜像同样经 `app.core.run` 启用安全日志。建议配置 `max-size: "10m"`、`max-file: "3"`；跨重启留存与集中搜索需要运行环境另行提供。管理员审计仍在 PostgreSQL，不能用尽力输出的运行日志代替。输出失败不会中断业务，但日志可能丢失。

验证：`uv run pytest tests/unit/test_operational_logging.py -q`。回滚恢复日志基础设施、编号处理和匹配的启动入口，无数据库迁移；管理员审计不变。

### 估算与餐单

文字模型返回整份热量和三大营养素，图片先识别品名及克数。工具检查质量、能量范围与营养一致性。餐单先按用户资料计算目标，再用模型生成并校验。详见[一日餐单](../docs/learning/feature-daily-planning.md)。

### 本地 Langfuse 调用追踪

根目录的独立 Compose 提供本地 Langfuse Web、Worker、Redis、PostgreSQL、ClickHouse 和 MinIO。先按 [`docs/learning/feature-observability.md`](../docs/learning/feature-observability.md) 生成 `.env.langfuse`、启动服务并在页面创建 `food-agent-dev` 项目。随后把项目 API Key 写入未提交的 `backend/.env`，设置：

```dotenv
TRACING_ENABLED=true
TRACING_BACKEND=langfuse
TRACING_HMAC_KEY=<openssl rand -base64 32>
TRACING_SERVICE_NAME=food-agent-backend
TRACING_SERVICE_VERSION=local-dev
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_BASE_URL=http://127.0.0.1:3001
LANGFUSE_ENVIRONMENT=development
```

重启 FastAPI 后配置才会生效。开发环境可选 Langfuse；生产环境仍只允许 Phoenix。Phoenix 只发送白名单运行指标；开发 Langfuse 另有清洗后的文字分析、检索与视觉识别摘要。视觉 Input 仅含格式、尺寸、字节数和版本，Output 仅含食物名、估算克数和置信度；不上传原图、Base64、图片引用或完整模型响应。新增的图节点、营养/规划工具、记忆、图片安全、检查点、保存和归档只记录必要指标，不上传身份、健康档案、偏好原文、向量、完整 Prompt 或思维链；周复盘不上传事实或建议正文。Qwen 和 Embedding 的人民币费用以 `cost.cny`、`cost.currency=CNY` 标记，不填入美元费用字段。详细覆盖范围和验收边界见上方教学文档。


DeepSeek 当前使用官方 API 标识 `deepseek-flash`；2026-10-23 核对时对应 `DeepSeek-V4.1-Flash-1017`，它是可变别名。提交的[价格快照](app/providers/reasoning/deepseek-price-2026-10-23.json)按峰时、缓存未命中的输入 USD 0.30 / 百万 token、输出 USD 1.20 / 百万 token 保守估算，不等于最终账单。旧 `deepseek-v4-flash` 官方仍可重定向，但本项目拒绝用它创建新策略或发起调用，避免旧身份和旧价格掩盖实际模型变化。

升级已有数据库先执行 `uv run alembic upgrade head`（包含 0034），再通过后台追加 `deepseek-flash` 策略并核对价格；只修改 `.env` 不会覆盖已批准的数据库策略。历史配置与运行快照保持原值。0034 降级时若存在新型号历史行，会保留扩展后的型号约束，避免删除或改写历史；旧代码仍会拒绝不支持的型号。回滚不应恢复旧别名继续付费调用。


#### Mem0 云端长期记忆

在未提交的 `backend/.env` 设置 `APP_ENV=local`、`MEMORY_PROVIDER_MODE=mem0`、`MEM0_API_KEY` 和 `MEM0_ENDPOINT=https://api.mem0.ai`，然后重启后端。使用锁定的 `mem0ai` 依赖，无需额外安装 OpenMemory 或自建向量库。`APP_ENV=test` 始终选择 Fake。

新增偏好先保存本地账本并唤醒后台同步；Mem0 仅接收白名单偏好和隔离用户标识。现有 Fake 编号不能直接交给 Mem0 编辑。获得该用户的云端迁移授权后，在 `backend/` 执行（替换用户 UUID）：

```bash
uv run python scripts/migrate_fake_memories.py --user-id <用户UUID>
uv run python scripts/migrate_fake_memories.py --user-id <用户UUID> --apply
```

第一条仅预览，第二条只给该用户的有效 Fake 副本建立迁移待办；重复执行不会重置已迁移或正在同步的记录。保留本地记录编号、正文、来源及创建时间。脚本限定本机 `food_agent_dev`，后端必须运行以处理待办；后台默认轮询间隔为 300 秒，新增记忆和删除操作会主动唤醒。迁移不修改数据库结构；失败保留本地正文和待办，不得用清库或盲目重建处理未知云端结果。

需要本地后台账号时，先在 `.env` 设置 `LOCAL_BOOTSTRAP_ADMIN_PASSWORD`（12–128 个字符），然后另开终端在 `backend/` 执行：

```bash
uv run python scripts/bootstrap_local_admin.py
```

使用 `admin@admin.com` 和自己设置的密码登录；重复执行不会重置已有管理员密码。

`bootstrap_local_admin.py` 只会在 `APP_ENV=local`、loopback 主机和固定 `food_agent_dev` 数据库上幂等创建 `admin@admin.com` 管理员，并保留角色审计记录。它要求在每台电脑未提交的 `backend/.env` 设置 `LOCAL_BOOTSTRAP_ADMIN_PASSWORD`；仓库和 `.env.example` 不保存密码。餐单生成只需要可用的文字模型和运行策略，无需加载食物数据。`setup_local_checkpointer.py` 只会在同一受保护的本地范围内幂等创建 LangGraph 的短期 State 表；它不会 reset、迁移或写入业务数据。缺少这一步时，存活检查仍可通过，就绪探针返回 503，Agent 分析不可用。

健康检查位于 `GET /api/v1/health`。从仓库根目录启动数据库和 Mailpit：

```bash
docker compose up -d --wait postgres postgres-test mailpit
```

连接边界：开发库 `localhost:5432/food_agent_dev`，测试库 `localhost:55432/food_agent_test`，Mailpit SMTP `localhost:1025`，UI `http://localhost:8025`。生产配置会拒绝弱密钥、非 Secure Cookie、通配 CORS、本地 Mailpit 和缺失 SMTP 凭据。

代码默认视觉模式为 Fake，但当前 `.env.example` 已显式开启 Qwen。只有在已人工核实 Model Studio 的区域、业务空间、模型可用性及数据处理条款后，才能在未提交的 `.env` 设置 `VISION_PROVIDER_MODE=qwen`、`QWEN_API_KEY`、业务空间的 `QWEN_BASE_URL`、模型和人民币价格快照。Qwen adapter 仅使用经过安全解码和元数据剥离后的短期图片引用；它不会记录图片、base64、prompt、完整模型输出或密钥。测试环境无条件使用 Fake Provider，不会触发付费模型调用。

图片分析先通过认证的 `POST /api/v1/agent/threads/image` 创建空图片线程，再以 multipart `POST /api/v1/agent/threads/{thread_id}/images` 上传且必须带 `Idempotency-Key`；不需要伪造文字命令。服务端先验证线程所有权，再按 MIME、大小、像素和真实解码规则归一化图片；持久化层只保留 opaque locator、digest、尺寸、过期/删除状态与受控调用计量。视觉调用结束后立即删除临时文件；保留 worker 会重试清理过期或待删除的 handle。线程快照只额外提供安全 recovery code，绝不公开 Provider 原文。

图片上传成功但识别立即失败时，先检查同一 `QWEN_BASE_URL`、Key 对应的 `/models` 是否包含 `QWEN_MODEL`；`404 / model_not_found` 是模型不可用，重传图片不会解决。适配器将其归为 `VISION_MODEL_UNAVAILABLE`，不自动换模型。当前模板使用 Qwen3-VL-Plus，并按北京区人民币原价设置三档输入/输出计量（每百万 Tokens：1/10、1.5/15、3/30）；切换模型时必须同步价格快照，不能沿用 Flash 价格。Qwen3-VL 请求像素最多为 16,777,216，适配器会收紧请求预算；上传安全像素上限独立保留。

测试必须显式使用 `APP_ENV=test` 和独立的 `TEST_DATABASE_URL`；配置保护会拒绝 SQLite、开发库以及不以 `_test` 结尾的测试库。

所有真实 PostgreSQL 测试 child 必须通过受版本控制的环境合同和唯一 wrapper 启动；wrapper 保持 `DATABASE_URL` 指向开发哨兵、`TEST_DATABASE_URL` 指向隔离库，拒绝同目标、非 loopback、错误端口或错误库名，且不回显密码：

完整测试通过 `pyproject.toml` 的 `--import-mode=importlib` 按完整模块路径加载，避免 unit 与 integration 下同名测试相互覆盖。测试服务需启动 `postgres-test` 与 Mailpit；本机运行完整门禁时设置 `SMTP_HOST=127.0.0.1 SMTP_PORT=1025`。

```bash
uv run python tests/run_pg.py --env-file .env.test.example -- uv run python -m pytest tests/integration -q
```

迁移命令在 `APP_ENV=test` 时只读取通过上述保护的 `TEST_DATABASE_URL`。全栈 E2E 会先清空隔离库，再从 `0001` 显式升级到 `head`；开发库绝不参与这个过程：

```bash
APP_ENV=test \
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/food_agent_dev \
TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:55432/food_agent_test \
uv run alembic upgrade head
```

完成后运行全部后端质量门禁：

```bash
APP_ENV=test DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/food_agent_dev \
TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:55432/food_agent_test \
uv run pytest -q
uv run ruff check .
uv run mypy app
```

管理员只能通过后端 CLI 创建或提升，公开注册和用户 H5 没有角色输入。首次 bootstrap 必须使用已有、已验证且 active 的用户并写入 `system:bootstrap` 审计 actor；后续提升必须显式提供已验证、active 的现有管理员与非空 reason：

```bash
uv run python -m app.admin.cli bootstrap \
  --email first-admin@example.com \
  --reason "initial production administrator"

uv run python -m app.admin.cli promote \
  --actor-email existing-admin@example.com \
  --email next-admin@example.com \
  --reason "approved operational access"
```

两条命令都只接受已存在的账号；角色变化和 `admin_role_audit` 记录在同一个数据库事务内提交。CLI 拒绝匿名、未验证/inactive/non-admin actor、自我提升和空 reason。

## 看板与后台调试路径

```bash
# Dashboard / weekly-review 的 fake-repository 单测与冻结 eval
uv run pytest tests/dashboard tests/evals/test_weekly_review_eval.py -q

# 管理员 Service 与 HTTPX 合约

# 真实 PostgreSQL read model / publication / records（通过受保护 wrapper）
uv run python tests/run_pg.py --env-file .env.test.example -- \
```

迁移沿单一链顺延： `0011/0012` 后依次使用 `0013`（本地日）、`0014`（completion projection）、`0015`（weekly cache）、`0016`（admin audit）、`0017`（catalog draft）、`0018`（catalog lifecycle）与 `0019`（runtime config）。随后是 `0020`（餐次）、`0021`（计划存档）、`0022`（餐食目录版本）、`0023`（成品菜候选）和 `0024`（候选可引用后台已发布目录）。只运行 `uv run alembic upgrade head`；不要手写 revision、跳过前驱或对开发库做测试 reset。

## 文件索引

| 路径 | 职责 |
|---|---|
| `AGENTS.md` | 后端局部实现与测试约束 |
| `ARCHITECTURE.md` | 后端模块地图、依赖方向、新代码落点和变更门禁 |
| `.gitignore` | 本地环境、缓存与测试产物排除规则 |
| `.env.example` | 可提交的本地环境模板；真实 Provider 需分别配置密钥，离线调试需改为 Fake |
| `.env.test.example` | 真实 PostgreSQL 测试 child 的固定、互异开发哨兵与测试库环境合同 |
| `pyproject.toml` | Python 包、运行依赖与测试配置 |
| `uv.lock` | 由 uv 维护的 Python 3.12+ 完整依赖锁；安装必须使用 `uv sync --locked` |
| `supply-chain-evidence-v1.schema.json` | 新增依赖人工或固定扫描器审核证据的版本化 JSON Schema |
| `supply-chain-evidence.json` | 当前新增依赖的 fail-closed 审核状态；`pending` 时禁止安装 |
| `validate_supply_chain.py` | 不执行 PATH 扫描器的供应链证据校验与自检 CLI |
| `alembic.ini` | Alembic CLI 与迁移脚本位置配置 |
| `app/` | FastAPI 应用代码 |
| `openapi-agent-v1.json` | 从运行时 FastAPI 生成并冻结的 Agent v1 公开合同；前端生成器会逐字校验 |
| `migrations/` | Alembic schema 变更脚本目录 |
| `evals/` | 无真实用户数据的 文字与多模态冻结评测案例、Fake 回放和离线 hash/语义校验器 |
| `scripts/` | 受保护的测试数据库初始化、开发规划种子与 Checkpointer 初始化、应用启动入口 |
| `tests/` | 单元、集成和 API 合约测试 |
| `app/dashboard/` | 用户看板读模型、签名 cursor、facts-first 周复盘 cache 与安全 graph |
| `app/admin/` | DB-RBAC、权限审计与模型运行配置 |
| `app/planning/` | 身体资料、目标、AI 餐单校验及版本存档。 |

### 正式餐单存档

`planning/archive_*` 提供 `/api/v1/planning/plans`（历史）、`/today`、`/{id}?version=N` 和 DELETE。运行完成与餐单版本同事务保存；迁移 `0021` 新增两张表。日期沿用确认的统计时区，旧临时结果不自动补存。详见 [教学文档](../docs/learning/feature-plan-archive.md)。

[新版离线评测与验证范围](evals/README.md)
