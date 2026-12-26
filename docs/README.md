# 项目文档

从[项目首页](../README.md)启动应用。要查某个功能，先看产品约定，再按教程进入源码和测试。

| 想解决的问题 | 先读这里 |
|---|---|
| 用户能做什么，怎样算验收完成 | [产品说明](product.md) |
| 模型、工具和数据库怎样协作 | [按功能学习](learning/README.md) |
| 如何运行、升级数据库或排查模型配置 | [后端运行手册](../backend/README.md) |
| 修改用户端或后台时，接口和组件放在哪里 | [用户端架构](../frontend/ARCHITECTURE.md) · [H5 设计规范](ui/h5-design-guidelines.md) · [管理后台架构](../admin-frontend/ARCHITECTURE.md) |
| 如何修改图、领域逻辑或存储 | [后端架构](../backend/ARCHITECTURE.md) · [迁移说明](../backend/migrations/README.md) |
| 如何验证改动 | [日常门禁](../.github/workflows/README.md) · [整份估算评测](../backend/evals/README.md) |
| 哪些结果有证据，发布还缺什么 | [按日期查验收记录](verification/README.md) · [后续事项](backlog.md) |

## 旧资料如何解读

迁移 `0036` 移除了食物目录、菜谱管理和相关向量索引。当前分析使用整份估算，规划由模型生成指定餐次。旧检索报告和当时的验收记录保留原始结论，仅用于追溯当时的版本。当前行为以源码、迁移和对应测试为准。

仓库约定见[开发规范](../AGENTS.md)。文档示例不包含真实密钥、凭据、原图、个人健康资料或完整模型思维链。
