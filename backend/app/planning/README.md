# Diet Planning Domain

## 职责

`service.py` 负责确定性目标、健康范围、营养差距和约束校验。模型提供名称、做法、配料、克数及整份营养。`agent/tools.py` 的 build_plan 接收模型结果，按餐次组装并检查排除项。`selection.py` 负责名称标准化和匹配。数据库只管理用户资料、版本与归属。

## 正式餐单存档

`archive_*` 管理独立于 Agent 保留策略的日期计划与完整版本。Archive Service 经 Port 访问存储，完成写入只 flush；AgentService 拥有同事务 commit。Repository 为统计日期读取 records 的 `DashboardTimezonePreference`，为写入串行化锁定 auth 的 User 主键，为可调整性只读取 AgentThread/AgentEvent；这些跨域 ORM 读取不返回原始用户资料。

| 文件 | 职责 |
|---|---|
| `archive_schemas.py` | 独立于 State 的报告、存档命令、今日/历史/详情严格 DTO。 |
| `archive_ports.py` | 存档读写与事务能力边界。 |
| `archive_repository.py` | 用户隔离、日期分页、版本快照、删除墓碑及并发锁。 |
| `archive_service.py` | 日期归属、去重、完成存档、读取及删除事务。 |
| `archive_api.py` | 受保护的今日、历史、版本详情与删除 API。 |
