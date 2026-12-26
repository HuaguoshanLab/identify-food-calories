# 餐食记录与看板

[记录页](components/RecordsPage.tsx)在服务端确认统计时区后读取今日、历史和周复盘数据。时区冲突时停止当前统计查询。用餐日期与营养汇总由服务端确定，[格式化函数](format.ts)只处理展示精度与时间转换。

[详情](components/MealRecordDetailPage.tsx)和[编辑页](components/MealRecordEditPage.tsx)支持核对、修改和删除记录。前端不计算营养值，不读取模型原始响应。

## 公开接口

- 分析页通过 [confirmMealRecord](api/client.ts) 和餐次、时间表单保存已确认的分析。两边共用 [formatFoodName](api/foodName.ts) 显示历史名称。
- 计划页通过同一接口的 `confirmDashboardTimeZone` 统一统计时区，通过 `confirmPlanMeal` 和 `deleteMealRecord` 确认或撤销。确认时只提交计划标识、版本、餐次、克数、时间、时区和幂等键。
- 其他功能只用公开接口，不共享组件和内部状态。保存与撤销的服务端规则见[餐食记录教程](../../../../docs/learning/feature-meal-records.md)。
