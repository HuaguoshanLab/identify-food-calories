# 个人上下文

[PersonalContextService.retrieve](service.py)先把本人当前有效的长期偏好转换成带来源的摘要，再追加最多三条匹配的餐食历史。用户现在明确的忌口优先于过去的饮食行为。

[仓储](repository.py)关联餐食记录，在 SQL 中按用户、可用状态和未删除条件筛选，再匹配 `safe_summary` 并按用餐时间排序。表名虽保留 `Embedding`，该查询使用 `ILIKE` 匹配文本。检索只接收用户身份和查询文本。旧检查点中的 `nutrition_knowledge` 仍可读取，新查询只返回偏好和餐食历史。

上层仅接收[安全摘要](ports.py)。此处无权修改偏好、计算营养或返回原始向量。跨用户隔离见[集成测试](../../tests/integration/test_retrieval_isolation.py)。
