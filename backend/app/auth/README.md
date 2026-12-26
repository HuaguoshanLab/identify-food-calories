# 注册、登录与会话

[认证接口](api.py)负责 Cookie、请求来源检查和 Bearer 身份提取。受保护的路由共用 `AuthenticatedPrincipal`。普通注册使用邮箱和密码，[成功重置密码](../accounts/service.py)可确认邮箱归属。

[应用服务](service.py)负责登录限流和会话生命周期，通过[仓储接口](ports.py)操作数据。[安全模块](security.py)封装 Argon2id、访问令牌校验和随机令牌摘要。刷新令牌原文只短暂出现在服务返回值和 HttpOnly Cookie 中，数据库保存 HMAC 摘要。[仓储](repository.py)在事务内锁定待消费令牌，支持轮换及重放时撤销同一会话的整组令牌。

持久化模型与公开响应分开，不返回密码、验证码或令牌摘要。计划存档仅锁定当前用户主键以串行化首次写入，不读取认证秘密或变更角色。

## 本地限流

Vite 代理会使不同账号的请求显示为同一回环来源。只有 `APP_ENV=local` 会按账号的临时摘要隔离该来源的失败计数。测试和生产环境保留共享来源限流。

[注册与登录教程](../../../docs/learning/feature-auth.md) · [密码恢复与会话撤销](../../../docs/learning/feature-account-recovery.md)
