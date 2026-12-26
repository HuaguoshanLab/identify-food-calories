# 餐食分析

[分析页](components/AnalyzePage.tsx)显示后端快照和[事件流](stream/useAgentEventStream.ts)中的进度。前端不持有图状态，不计算营养值，不保存访问令牌。

## 追问与确认

- 后端允许 `can_accept_estimate` 时，[追问卡](components/ClarificationCard.tsx)才显示保留估算的选项，默认不选。照片名称题可按 `can_set_grams` 同时补重量。新输入取消保留，失败时保留输入，换会话或问题时重置。
- 报告项同时标记 `is_estimated` 和 `check_portion: true` 时，提示用户可调整份量。提示本身不发请求。已保存、已删除、手动改重和旧报告没有该提示。
- 确认保存时调用[记录模块公开接口](../records/api/client.ts)的 `confirmMealRecord` 和餐次、时间表单。双方共用 [formatFoodName](../records/api/foodName.ts) 展示历史做法名称，不改写原始标识。

计划页复用 [进度文案](api/stream.ts)。目前它还直接引用本模块的事件流和进度组件，涉及的依赖边界见[用户端架构](../../../ARCHITECTURE.md)。
