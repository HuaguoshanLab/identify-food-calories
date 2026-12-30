# 自动化检查

[质量工作流](quality.yml)定义日常门禁。检查范围以工作流中的命令和浏览器矩阵为准。

| 范围 | 执行内容 |
|---|---|
| [后端](../../backend/README.md) | 核验审批记录、当前依赖和 uv 锁文件，运行 Ruff、mypy、通过 `tests/run_pg.py` 运行 pytest 和[整份估算离线回归](../../backend/evals/README.md) |
| [用户端](../../frontend/README.md)与[管理后台](../../admin-frontend/README.md) | 安装锁定依赖、类型检查、单测、生产包校验，用户端另跑 ESLint |
| 浏览器 | 用户端的记录看板、计划与错误恢复、追问专项、餐食分析和进度防重，以及后台模型策略和管理员操作 |

[历史食物检索检查](food-search-evaluation.yml)独立运行 `test_food_search_eval_contract.py`，验证已归档的[检索证据](../../backend/evals/food_search/README.md)。它不构建线上索引，也不评价当前整份估算的准确度。

CI 使用隔离库和模型替身。工作流中的卷清理由临时运行环境承担，不能在有开发数据的本机照搬。真实模型、完整浏览器场景和生产环境仍需单独验收。
