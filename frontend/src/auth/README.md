# 用户登录与会话

[认证请求](api.ts)访问公开的 `/api/v1/auth/*` 和 `/api/v1/users/*`。表单使用 React Hook Form 与 Zod 校验输入，最终身份、权限和验证码状态由后端决定。

- 注册只提交邮箱和密码，成功后进入登录页。登录返回地址只接受已登记的同源受保护路由。
- [忘记密码](ForgotPasswordPage.tsx)提交邮箱后进入[重置页](ResetPasswordPage.tsx)。页面先验证六位验证码，再提交新密码。恢复上下文由服务端管理，需要重新申请时返回第一步。
- [AuthProvider](AuthProvider.tsx)将访问令牌保存在内存。刷新后通过 `/users/me` 恢复身份。并发刷新在页面内合并，同源标签页通过 [Web Locks](refreshCoordinator.ts) 协调。
- [设备列表](SessionList.tsx)管理会话查询和撤销。当前设备走退出流程，撤销其他设备需要二次确认。

不读取 Cookie 内容，不把身份写入浏览器持久化存储，不访问后台接口。相关验证见[认证表单测试](AuthForms.test.tsx)和[会话测试](AuthSession.test.tsx)。
