# 后台登录与会话

[登录页](AdminLoginPage.tsx)使用公开的认证接口。[刷新页面时](session.ts)，浏览器携带 HttpOnly Cookie 请求 `/api/v1/auth/refresh`，再通过 `/api/v1/users/me` 取得身份。访问令牌只保存在内存。[路由守卫](AdminRouteGuard.tsx)调用 `/api/v1/admin/probe` 确认后台权限。后端对每个管理请求独立检查当前角色。

[身份管理](AdminAuthProvider.tsx)在账号变化时清空查询缓存，防止迟到的恢复响应覆盖新登录或退出操作。恢复失败时回到登录页，合法的 `returnTo` 可用于返回原路径。退出同时请求服务端注销会话。

## 本地联调

同一主机上的 Cookie 不按端口隔离，Web Locks 只协调同源标签页。用户端 5178 和后台 5179 同时登录不同账号时，刷新可能互相影响。需要同时测试两个身份时使用独立的浏览器配置文件。

[会话恢复测试](AdminSessionRestore.test.tsx) · [权限与审计](../../../docs/learning/feature-admin-permissions.md)
