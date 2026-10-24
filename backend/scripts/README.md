# Backend Scripts

## 职责

`scripts/` 保存受版本控制的后端运维入口。它们只编排已有的公开初始化接口，不承载 HTTP 路由、业务规则或 ORM 模型。

## 允许依赖

- 可调用 `app.core.config` 的 fail-closed 配置 guard、Alembic 与既有命令行入口。
- 测试数据库动作只允许使用 `validate_test_database_configuration()` 返回的隔离测试 URL；本机开发 Checkpointer 初始化只允许固定的 loopback `food_agent_dev`。
- 禁止读取或改写 `DATABASE_URL` 以把开发库伪装成测试库，禁止把密码写进错误输出。

## 入口分类

| 类别 | 脚本 | 使用时机 |
|---|---|---|
| 首次本地初始化 | `bootstrap_local_planning_data.py` | 首次启动或开发库重建后，幂等导入受控食材和菜谱。 |
| 首次本地初始化 | `setup_local_checkpointer.py` | 为 loopback `food_agent_dev` 幂等创建 LangGraph Checkpointer 表。 |
| 可选本地管理 | `bootstrap_local_admin.py` | 需要管理后台账号时运行；密码只来自未提交 `.env`。 |
| 自动化测试 | `run_initialized_app.py` | 隔离 E2E/集成环境的 reset、迁移、Checkpointer、seed 和 Uvicorn 统一入口；不得对开发库运行。 |
| 自动化测试 | `setup_checkpointer.py` | 只对 guard 验证后的 `TEST_DATABASE_URL` 创建 Checkpointer schema。 |
| 评测展示校正 | `langfuse_eval_display.py` | 只对已复核真实检索报告对应的 Trace/根 Observation 澄清直接入口覆盖范围；独立记录展示层 hash，不改预期、断言 ID、状态或分数。 |

日常启动：完成必要初始化后，运行 `uv run alembic upgrade head` 和 `uv run python -m app.core.run`。后者关闭 Uvicorn 原始访问日志，并使用应用的安全日志配置；不自动初始化或修改数据库。本目录当前没有废弃脚本。
