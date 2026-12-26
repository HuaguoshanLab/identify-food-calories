# 找回密码

[恢复接口](api.py)通过 HttpOnly Cookie 传递恢复上下文。[应用服务](service.py)负责申请、重发、验证和重置。申请接口对不存在或不可用的账号返回相同的公开结果，避免泄露邮箱是否已注册。

重置时再次检查挑战状态和验证码。修改密码、确认邮箱归属、消费验证码与撤销旧会话在同一个事务中完成。服务通过[持久化接口](ports.py)操作数据库，通过[邮件接口](../notifications/ports.py)发信。具体的 SQLAlchemy 仓储不处理 HTTP 或 SMTP。

[找回密码与设备管理教程](../../../docs/learning/feature-account-recovery.md) · [注册与登录](../auth/README.md)
