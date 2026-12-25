# 01 邮箱密码注册与登录

第一次使用时，用户只填写邮箱、密码和确认密码。无需收邮件即可登录。邮箱地址用于标识账号，此时还不能证明邮箱归属。

## 请求经过哪些步骤

```text
注册表单 → POST /api/v1/auth/register → 201 → 登录页 → 登录 → 用户会话
```

## 跟着代码走

1. [RegisterPage](../../frontend/src/auth/RegisterPage.tsx) 在浏览器检查两次密码，仅提交邮箱与密码。
2. [register](../../backend/app/auth/api.py) 把请求交给 [RegistrationService.register](../../backend/app/auth/service.py)。邮箱去空格转小写，密码只存摘要，角色固定为 user。直接激活，email_verified_at 留空。
3. 创建成功返回 REGISTERED 和下一步 login。登录后由服务端校验凭据并管理会话，注册本身不签发令牌。

## 换一种输入

重复邮箱返回 409，不覆盖旧密码。注册不产生验证码。忘记密码仍要收取并验证重置码，成功重置可证明邮箱归属。管理员提升继续检查邮箱验证。

## 本地复现

从 backend 目录执行，先启动 postgres-test 和 mailpit。

```bash
uv run python tests/run_pg.py --env-file .env.test.example -- uv run pytest -q tests/auth/test_registration_verification.py
```

从 frontend 目录运行，观察上面的状态变化。每条命令单独准备测试库。

```bash
npm run test:e2e -- auth-skeleton.spec.ts
```

## 理解检查

邮箱唯一性在哪里保证？注册成功为什么还要登录？哪一步证明邮箱归属？

按上文函数出现的顺序阅读。测试使用隔离 PostgreSQL 与模拟模型，只验证业务流程和约束，不能证明真实模型精度。
