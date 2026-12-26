# 饮食偏好

这里集中展示、添加、编辑和删除影响后续建议的长期偏好。页面通过[公开接口](api/client.ts)读取已授权的偏好，不显示外部标识、向量、原始对话或内部同步状态。

[计划页](../plans/README.md)只调用 `getMemoryPreferenceSummary` 获取分类后的复核摘要。修改偏好统一回到本功能。外部副本和删除重试由[后端记忆模块](../../../../backend/app/memory/README.md)处理。
