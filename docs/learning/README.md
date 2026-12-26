# 功能学习指南

从一个用户动作开始，沿着教程找到入口、后端关键函数和对应测试。先看[文字分析](feature-text-analysis.md)和[餐食记录](feature-meal-records.md)，可以直接理解报告、检查点与正式记录的区别。整体关系见[架构图](../../README.md#架构)。

## 分析和记餐

| 功能 | 读完能解释 |
|---|---|
| [文字分析](feature-text-analysis.md) | 明确克数、日常份量和缺失信息分别怎么处理 |
| [图片识别](feature-image-analysis.md) | 安全上传、堆叠与遮挡、件数分歧如何影响追问 |
| [追问和恢复](feature-clarification.md) | 如何保留已确认项，以及等待补答为什么不占用执行时间 |
| [重量换算](feature-weight.md) | 哪些输入能换算为克，何时需要重新填写 |
| [整份营养估算](feature-nutrition.md) | 怎样校验模型估算，改克数和改做法有什么区别 |
| [餐食确认与撤销](feature-meal-records.md) | 分析和计划两种来源如何保存、防重、修改和撤销 |

## 计划与复盘

| 功能 | 读完能解释 |
|---|---|
| [长期饮食偏好](feature-memory.md) | 怎样区分当餐要求和长期偏好，删除后如何处理外部副本 |
| [个人资料与目标](feature-profile-targets.md) | 后端如何计算目标，什么情况下能用于看板 |
| [生成一日餐单](feature-daily-planning.md) | 如何利用近期历史减少重复，约束不满足时怎么办 |
| [单餐调整](feature-plan-adjustment.md) | 换一餐时如何保留其余餐次，如何区分新操作和网络重试 |
| [存档与历史版本](feature-plan-archive.md) | 为什么刷新后还能查看今天的餐单和旧版本 |
| [记录与看板](feature-dashboard.md) | 时区、日期归属、摄入汇总和分页如何协作 |
| [每周复盘](feature-weekly-review.md) | 如何限制模型可用的事实和建议，何时复用结果 |

## 账号、管理与排错

| 功能 | 读完能解释 |
|---|---|
| [注册与登录](feature-auth.md) | 注册、获得登录会话和证明邮箱归属有何区别 |
| [找回密码与设备管理](feature-account-recovery.md) | 如何防止重置码重放，并让旧会话失效 |
| [权限与审计](feature-admin-permissions.md) | 谁能变更角色，怎样防止越权并追溯变更 |
| [模型策略与运行记录](feature-runtime-operations.md) | 新策略何时生效，如何解释旧运行的失败 |
| [运行日志](feature-operational-logging.md) | 如何从响应头找到同一次请求的安全日志 |
| [Langfuse 追踪](feature-observability.md) | 如何定位耗时、检查模型调用与恢复过程，哪些数据禁止导出 |

## 如何验证

教程中的命令用于复现指定分支。运行前先按[后端测试说明](../../backend/README.md#测试与质量检查)准备隔离库，或按[用户端](../../frontend/README.md)和[后台](../../admin-frontend/README.md)说明运行浏览器用例。Fake Provider 适合验证流程，不能衡量真实模型准确度。

[项目文档](../README.md) · [评测合同](../../backend/evals/README.md) · [按日期查验收记录](../verification/README.md)
