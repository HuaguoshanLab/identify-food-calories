# 运行诊断

[运行列表](RunsPage.tsx)用相同的 UTC 窗口请求终态指标和分页列表，按服务端返回的游标翻页。[详情抽屉](RunDetailDrawer.tsx)展示后端允许返回的运行和模型调用信息。

[请求层](api.ts)只访问公开后台接口，校验筛选字段和响应结构。认证使用后台内存会话，不持久化令牌、游标或详情，不直接访问数据库和模型服务。

[筛选、授权与详情测试](RunsPage.test.tsx) · [模型策略与运行记录](../../../../docs/learning/feature-runtime-operations.md)
