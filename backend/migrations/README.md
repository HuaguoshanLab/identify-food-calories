# 数据库迁移

业务表由 Alembic 管理，LangGraph 检查点使用独立的初始化流程。[后端手册](../README.md#已有数据库升级)提供备份、升级和检查命令。完整顺序以 [versions](versions/) 中的 `down_revision` 为准。

| 版本 | 对已有库的影响 |
|---|---|
| [0033](versions/0033_checkpoint_cleanup_revision.py) | 增加 `agent_threads.checkpoint_cleared_revision`。空值表示尚未记录清理完成 |
| [0034](versions/0034_canonical_deepseek_flash.py) | 扩展型号约束以兼容历史记录。需要另行配置新的文字模型策略 |
| [0035](versions/0035_meal_estimate_snapshot.py) | 增加可空的 `meal_record_items.original_serving`。历史记录不批量改写 |
| [0036](versions/0036_retire_catalog.py) | 删除 29 张旧目录、菜谱和向量相关表，保留个人记录、计划与偏好。降级只恢复表结构，旧数据需要备份 |
| [0037](versions/0037_plan_meal_records.py) | 增加餐单来源、归属外键、来源约束和有效餐次唯一索引。存在计划来源记录时，即使已撤销也会拒绝降级 |

## 旧分支同号迁移

部分旧开发分支用 `0033` 移除了 `meal_records` 对 `agent_runs`、`agent_threads` 的三个来源外键。切换分支后，单看版本号会漏掉这项差异。下面的只读查询可核对目标库的实际结构。

```sql
SELECT version_num FROM alembic_version;

SELECT column_name FROM information_schema.columns
WHERE table_schema = 'public' AND table_name = 'agent_threads'
  AND column_name = 'checkpoint_cleared_revision';

SELECT conname, convalidated FROM pg_constraint
WHERE conrelid = 'public.meal_records'::regclass
  AND conname IN ('fk_meal_records_source_run_id',
                  'fk_meal_records_agent_thread_id',
                  'fk_meal_records_agent_run_id');
```

当前链从 `0033` 起应有清理字段和三个已验证的外键。若版本为 `0033` 且两组查询都为空，先查明原分支脚本，在备份副本检查来源记录是否仍存在。确认与旧分支一致后，用**原分支的迁移脚本**回退至 `0032` 并复核外键，再切换到当前迁移链升级。当前分支的同号脚本无法恢复那些外键。

若存在缺失的来源记录、部分字段或其他差异，停止升级并核对一致备份。不要手改版本号、伪造来源或删除餐食来绕过检查。升级后运行[就绪校验](../app/core/provision.py)并单独核对上述结构。
