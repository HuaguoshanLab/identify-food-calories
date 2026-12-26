# 后端运维脚本

日常启动和完整初始化见[后端手册](../README.md)。专项脚本的目标环境不同，先确认库名、运行环境和权限。

| 用途 | 入口与边界 |
|---|---|
| 本地管理员 | [bootstrap_local_admin.py](bootstrap_local_admin.py)仅对本机开发库生效，不重置已有账号的密码 |
| 单独初始化检查点 | [本地入口](setup_local_checkpointer.py)限定 `food_agent_dev`。[测试入口](setup_checkpointer.py)仅接受通过测试保护的目标 |
| 自动化环境 | [run_initialized_app.py](run_initialized_app.py)会重置隔离库、执行迁移并启动服务，禁止指向开发库 |
| 旧检索报告 | [langfuse_eval_display.py](langfuse_eval_display.py)用于历史评测显示校正，不修改判分和断言 |

## 将已有 Fake 偏好迁到 Mem0

先确认已获得对应用户授权，配置 Mem0 并启动本地后端。仅限本机开发库。在 `backend/` 先预览，再决定是否创建同步任务。

```bash
uv run python scripts/migrate_fake_memories.py --user-id "$USER_ID"
uv run python scripts/migrate_fake_memories.py --user-id "$USER_ID" --apply
```

将 `USER_ID` 设为已授权用户的 UUID。[迁移脚本](migrate_fake_memories.py)为符合条件的副本创建同步待办，保留本地记录标识、正文、来源与创建时间。已有任务和已同步记录不会重置。外部结果不明时先检查账本和任务状态，避免清库或重复写入。
