# 长期饮食偏好

[记忆服务](service.py)只管理白名单饮食偏好。PostgreSQL 中的 `PreferenceMemoryLedger` 决定用户归属和可见性。[仓储](repository.py)按用户隔离读写，维护写入和删除任务。Mem0 保存可删除的外部副本。

## 写入与恢复

- 用户直接表达偏好时，先用不含个人信息的请求键登记写入意图，再调用[模型适配器](providers.py)。已确认内容使用 `infer=False`。重试只在同一用户下精确匹配 `metadata.request_key`，不能用语义相似度判断是否重复。
- 检索按 `filters.user_id` 隔离，以 `top_k` 限量。编辑使用 `text` 并保留原有元数据。只有明确收到 `MemoryReplicaMissing` 时才重建已授权的副本，超时和归属错误不能当作缺失。
- Fake 副本只存在于当前实例。切换到 Mem0 后，用[迁移脚本](../../scripts/README.md)将已授权的旧副本加入写入队列。待处理内容可以更新，已领取、结果未知或失败的任务会返回冲突，避免重复写入。迁移不恢复已删除的偏好。

公开响应不暴露外部标识、原始请求或运行编号。禁止向外部记忆服务传递完整对话、图片、向量或模型推理过程。详见[长期偏好教程](../../../docs/learning/feature-memory.md)。
