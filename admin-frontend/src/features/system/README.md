# 账号与角色管理

[账号页](UsersPage.tsx)提供查询、分页和管理员角色的授予与撤销。变更前需要确认操作并填写原因。[角色页](RolesPage.tsx)解释 `user` 与 `admin` 的固定权限和账号统计。

[请求与校验](api/index.ts)集中访问 `/api/v1/admin/users` 和 `/api/v1/admin/roles`。界面禁用自操作，后端负责最终授权和审计。页面不读取密码、会话、健康资料、餐食或对话正文。

[角色变更测试](UsersPage.test.tsx) · [权限与审计](../../../../docs/learning/feature-admin-permissions.md)
