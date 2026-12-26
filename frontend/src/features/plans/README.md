# 饮食计划

用户从「我的」进入[个人资料页](components/PersonalProfilePage.tsx)保存资料与目标。[计划页](components/PlanPage.tsx)读取已保存资料并复核偏好，再生成或调整三餐。[计划历史](components/PlanHistoryPage.tsx)与[计划详情](components/SavedPlanPage.tsx)展示正式存档和历史版本。

## 与其他功能协作

- 通过[偏好摘要](../memory/api/client.ts)的 `getMemoryPreferenceSummary` 只读复核忌口和口味。编辑统一在偏好页完成。
- 通过[记录接口](../records/api/client.ts)的 `confirmDashboardTimeZone` 确认统计时区。[逐餐记录](components/PlanMealRecordAction.tsx)使用公开时间表单、`confirmPlanMeal` 和 `deleteMealRecord` 确认或撤销实际摄入，随后刷新今日计划与统计。
- [规划进度](components/SafePlanningProgress.tsx)复用分析的进度文案。计划页对分析模块私有组件及事件流的现有依赖见[用户端架构](../../../ARCHITECTURE.md)。

目标由后端计算。浏览器不持久化健康资料，不导入偏好或记录模块的私有状态与组件。
