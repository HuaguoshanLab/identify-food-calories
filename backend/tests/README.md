# 后端测试

[运行手册](../README.md#测试与质量检查)给出启动依赖、完整测试和静态检查命令。新增用例按需要验证的边界选择位置。

| 测试目标 | 做法 |
|---|---|
| 领域规则、拒绝分支、事务 | 使用 fake repository，测试对应服务，明确断言提交和回滚 |
| 模型、图节点、追问和终止 | 使用 Fake Provider，检查输出校验、调用次数和限制分支 |
| 路由与身份 | 用 HTTPX 或 TestClient 验证公开请求、响应和权限，不能只依赖前端隐藏 |
| 迁移、仓储、外键和并发 | 使用真实的隔离 PostgreSQL，通过 [run_pg.py](run_pg.py) 运行 |
| 架构边界 | [模块 README](architecture/test_directory_contract.py)与[图层导入](architecture/test_agent_graph_imports.py)检查 |
| 评测 | [现行整份估算回归](../evals/README.md)和[历史检索证据](../evals/food_search/README.md)分别核验 |

在 `backend/` 运行下例之前，先在仓库根目录启动 `postgres-test` 和 `mailpit`。测试库配置不符合约束时应停止。测试初始化可能重建隔离库，不能与 E2E 或评测共用同一运行时段。

```bash
uv run python tests/run_pg.py --env-file .env.test.example -- \
  uv run pytest -q tests/integration/test_meal_records.py tests/integration/test_diet_planning_agent_api.py
```

[偏好写入并发](integration/test_memory_direct_write_idempotency.py)和[公开 API](integration/test_direct_memory_public_api.py)另覆盖异步同步与恢复。涉及邮件和来源校验时核对本机 SMTP、CORS 和测试配置。开发数据库不参与这些测试。
