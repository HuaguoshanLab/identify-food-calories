# 后端运行手册

FastAPI 提供用户端和管理端的公开接口，LangGraph 编排餐食分析、饮食规划和周复盘。模块职责见[后端架构](ARCHITECTURE.md)。以下命令默认在 `backend/` 执行。

## 首次初始化

先在仓库根目录执行 `docker compose up -d --wait postgres mailpit`，再进入 `backend/`。

```bash
uv python install 3.12
uv run --no-project --python 3.12 python validate_supply_chain.py verify
uv lock --check
uv sync --extra dev --locked
[ -f .env ] || cp .env.example .env
```

[依赖校验](validate_supply_chain.py)先核对完整的[历史审批记录](supply-chain-evidence.json)，再检查仍在使用的已审依赖及锁文件中的制品哈希格式。历史记录中的 Promptfoo 和 Python 包 pgvector 已退出当前安装清单。PostgreSQL 仍需要 `vector` 扩展以运行历史迁移并读取现有表。锁文件中的其他包不因此获得人工审批。

**先选择运行模式。** [环境模板](.env.example)启用了 DeepSeek、Qwen、Mem0 和 Langfuse。直接复制后有些凭据为空。只在本机验证页面和流程时，可在未提交的 `.env` 中设置以下值，保持 `APP_ENV=local`、本地数据库地址和两个前端的 CORS 来源。

```dotenv
REASONING_PROVIDER_MODE=fake
VISION_PROVIDER_MODE=fake
MEMORY_PROVIDER_MODE=fake
TRACING_ENABLED=false
```

Fake 只用于复现流程。需要真实能力时按下方配置，先核对服务地址、密钥、价格和数据处理范围。应用内发起 Agent 请求仍要通过后台策略检查。

设置 `LOCAL_BOOTSTRAP_ADMIN_PASSWORD` 为本机独有的 12 至 128 字符密码，再初始化新的开发库。已有数据库先看[升级步骤](#已有数据库升级)。

```bash
uv run python -m app.core.provision --expected-database food_agent_dev
uv run python scripts/bootstrap_local_admin.py
```

[初始化命令](app/core/provision.py)先核对目标库名，再运行 Alembic 和 LangGraph 的检查点初始化。若后一步失败，修复配置后重跑同一命令。[本地管理员脚本](scripts/bootstrap_local_admin.py)仅允许在本机开发库创建 `admin@admin.com`，重复执行不会重置已有密码。

### 模型配置与预算

- **文字模型**。启用 `REASONING_PROVIDER_MODE=deepseek` 时，配置 `DEEPSEEK_API_KEY`、`DEEPSEEK_MODEL=deepseek-flash` 和匹配的价格快照。当前[项目快照](app/providers/reasoning/deepseek-price-2026-10-23.json)按每百万输入、输出 token 分别 0.30、1.20 美元估算，仅表示项目的计量依据。旧名 `deepseek-v4-flash` 会被当前适配器拒绝。
- **管理策略**。在后台「模型服务配置」核对模型、启用状态、单次和周期预算。升级旧策略时追加版本并复核原预算，历史快照保留。仅修改 `.env` 无法更新数据库里的策略。即使 `/ready` 正常，缺失、已停用、旧型号或零预算策略也会拒绝新运行。
- **首次创建策略的可选命令**。仅当接受[CLI](app/admin/cli.py)内置的启用状态、单次 0.02 美元和周期 12 美元上限时，使用下方命令。已有策略请通过后台修改，避免覆盖自定义预算。

```bash
uv run python -m app.admin.cli runtime-config --actor-email admin@admin.com \
  --reason "初始化本地文字模型策略" --idempotency-key local-initial-meal-policy-v1
```

- **图片模型**。设置 `VISION_PROVIDER_MODE=qwen`，核对业务空间、区域、`QWEN_BASE_URL`、`QWEN_MODEL`、`QWEN_API_KEY` 及对应分档人民币价格。`VISION_MODEL_UNAVAILABLE` 时先检查该端点和账号是否支持指定模型。上传安全限制与推理像素预算分别生效，详见[图片分析](../docs/learning/feature-image-analysis.md)。
- **长期偏好**。本地账本控制可见性。启用 `MEMORY_PROVIDER_MODE=mem0` 还需 `MEM0_API_KEY` 和 `MEM0_ENDPOINT`。测试环境强制使用替身。已有 Fake 副本的迁移见[运维脚本](scripts/README.md)。
- **追踪**。可选[本地 Langfuse](../docs/learning/feature-observability.md)。没有启动对应服务时，关闭 `TRACING_ENABLED` 可避免持续导出失败。修改环境后重启后端。

### 启动和排错

只运行后端用 `uv run python -m app.core.run --reload`。同时运行两个前端时，改用[根目录启动脚本](../dev.py)，避免重复占用 8000 端口。

默认以 `LOG_LEVEL=INFO`、`LOG_FORMAT=text` 输出到终端。需要按请求编号检索结构化日志时，在本地 `.env` 设置 `LOG_FORMAT=json` 后重启后端。

| 现象 | 核查顺序 |
|---|---|
| 进程启动失败 | 检查端口、环境、模型名称和必需凭据，确认数据库可连接 |
| `GET /api/v1/health` 正常，`GET /api/v1/ready` 返回 503 | 检查运行时、业务库连接、Alembic 版本、检查点表和独立的检查点连接池。就绪探针只读，不会建表或调用模型 |
| 业务请求失败 | 用响应头 `X-Request-ID` 在终端查找同一请求，结合后台运行审计查看失败分类。[日志字段与隐私边界](../docs/learning/feature-operational-logging.md) |
| 收不到重置码 | 核对 SMTP 指向本地 1025，打开 [Mailpit](http://127.0.0.1:8025/)。普通注册无需验证码 |

## 已有数据库升级

1. 停止应用写入，核实 `APP_ENV`、数据库地址和库名。执行 `uv run alembic current` 和 `uv run alembic heads`，对照[迁移说明](migrations/README.md)。遇到不同分支共用 `0033` 时，先核对实际字段和外键。
2. **先备份再升级。** `0036` 会删除 29 张旧目录、菜谱和向量表，降级只能恢复空表。以下示例在仓库根目录备份开发库，归档放在仓库外。

```bash
umask 077
mkdir -p ../food-agent-backups
backup_dir=$(mktemp -d ../food-agent-backups/food_agent_dev.XXXXXX) &&
docker compose exec -T postgres pg_dump -U postgres -d food_agent_dev -Fc > "$backup_dir/food_agent_dev.dump" &&
docker compose exec -T postgres pg_restore --list < "$backup_dir/food_agent_dev.dump" > /dev/null
```

3. 归档目录可读只说明文件可解析。先恢复到独立库并比对数据，在副本演练升级。确认迁移链一致后，在 `backend/` 运行以下命令，再启动应用核对 `/api/v1/ready`、历史餐食和计划。正常升级无需重新创建账号或导入食物库。

```bash
uv run python -m app.core.provision --expected-database food_agent_dev
uv run alembic current
```

## 测试与质量检查

在根目录运行 `docker compose up -d --wait postgres-test mailpit`。后端的数据库测试统一使用[隔离入口](tests/run_pg.py)和[测试配置](.env.test.example)。数据库测试、浏览器测试和评测分开运行，避免相互重置数据。不要对开发库执行测试初始化。

```bash
uv run ruff check app
uv run mypy app --no-incremental
uv run pytest -q tests/architecture
SMTP_HOST=127.0.0.1 SMTP_PORT=1025 uv run python tests/run_pg.py --env-file .env.test.example -- uv run pytest -q
```

[测试分层](tests/README.md) · [整份估算回归与历史评测](evals/README.md) · [CI](../.github/workflows/quality.yml)

## 容器部署与恢复

[应用 Compose](../docker-compose.app.yml)使用独立的 `food_agent` 库。先准备生产环境的 `backend/.env`，包括强随机密钥、Secure Cookie、明确的 CORS 来源、真实 SMTP 和实际启用的模型配置。通过安全环境注入 `POSTGRES_PASSWORD`，不要把凭据写入命令历史。已有库先备份，备份命令采用上面的做法，将 Compose 参数换为 `-f docker-compose.app.yml`、数据库名换为 `food_agent`。

以下命令在仓库根目录执行。先释放本地开发应用使用的 5178、5179 端口。

```bash
docker compose -f docker-compose.app.yml build
docker compose -f docker-compose.app.yml run --rm migrate
docker compose -f docker-compose.app.yml up -d backend frontend admin-frontend
docker compose -f docker-compose.app.yml ps
docker compose -f docker-compose.app.yml logs backend
```

首个管理员可对已有、有效且邮箱已验证的用户运行 `uv run python -m app.admin.cli bootstrap --email first-admin@example.com --reason "初始化首位管理员"`。后续由已授权管理员在后台变更角色，或使用 `promote --actor-email existing-admin@example.com --email next-admin@example.com --reason "经批准授予管理权限"` 子命令。先核对执行环境指向目标库。公开注册不能指定角色。

回退前保留上一版应用镜像，核查数据库兼容性。在独立数据库实际恢复备份、验证公开 API 和业务流程后再切换。禁止用清库代替回退。单机 Compose 不覆盖公网 TLS、密钥托管和生产恢复验收。
