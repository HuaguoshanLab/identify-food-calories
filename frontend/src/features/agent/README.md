# Agent Feature

## 职责

`agent/` 承载用户可见的餐食分析交互。页面只呈现来自运行时 API 合约的状态；它不保存 access token、不持有 Graph State，也不计算或编造营养数值。

`ClarificationCard` 只在后端授予 `can_accept_estimate` 时显示保留估算，默认不选。照片的名称题可按 `can_set_grams` 同时补重量。输入新值会取消保留，提交失败保留输入，换会话或问题后重置。核对完成仍需用户另行确认保存。

报告项同时标记 `is_estimated` 和 `check_portion: true` 时，`AnalyzePage` 在对应食物下面提示可调整份量。该提示不会提交 `/input` 或保存餐食。已保存、已删除、手动改重和旧报告没有这条提示。

## 允许依赖

- 分析页与记录页共用 `features/records/api/foodName.ts` 的 `formatFoodName` 展示历史做法名称，不改写原始记录或用展示名替换项目标识。
- 可以依赖 React、`components/ui/`、认证上下文公开的运行时请求能力，以及后续由 OpenAPI 生成的 API 文件。
- 为完成“分析完成后确认保存”这一用户动作，`components/AnalyzePage.tsx` 可以调用 `features/records/api/client.ts` 的公开 `confirmMealRecord` 及其导出的餐次/时间表单合同；不得导入 records 的组件、schema 私有实现或状态。
- 禁止依赖后端源码、数据库、模型 Provider、LangGraph 或浏览器持久化 token。

## 文件索引

| 目录 | 职责 |
|---|---|
| `api/` | 仅保存运行时 OpenAPI 生成的公开 API 客户端与校验器。 |
| `stream/` | 认证 fetch 的 SSE 传输边界；分片由 `eventsource-parser` 处理。 |
| `components/` | 分析页的可访问 UI 组合；重量完整提交后端、校验失败保留输入，不拥有 Graph State 或营养计算。 |
