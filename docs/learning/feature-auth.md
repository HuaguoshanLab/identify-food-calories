# 邮箱密码注册与登录

[返回功能学习总目录](README.md)

第一次使用时，用户只填写邮箱、密码和确认密码。无需收邮件即可登录。邮箱地址用于标识账号，此时还不能证明邮箱归属。

## 请求经过哪些步骤

```text
注册表单 → POST /api/v1/auth/register → 201 → 登录页 → 登录 → 用户会话
```

## 跟着代码走

1. [RegisterPage](../../frontend/src/auth/RegisterPage.tsx) 在浏览器检查两次密码，仅提交邮箱与密码。
2. [register](../../backend/app/auth/api.py) 把请求交给 [RegistrationService.register](../../backend/app/auth/service.py)。邮箱去空格转小写，密码只存摘要，角色固定为 user。直接激活，email_verified_at 留空。
3. 注册成功返回 `REGISTERED`，下一步是 `login`。注册接口不签发令牌。登录时 `AuthenticationService.login` 核对密码和限流状态，建立设备会话。
4. 短期访问令牌保存在浏览器内存，刷新凭据通过 HttpOnly Cookie 传送。`refresh` 轮换凭据，`authenticated_session` 核对登录状态。设备撤销与重置密码见[账号管理](feature-account-recovery.md)。

`email_verified_at` 为 `None` 代表尚未证明邮箱归属。它与 `is_active` 分别表达邮箱状态和账号是否可用。

## 换一种输入

重复邮箱返回 409，不覆盖旧密码。注册不产生验证码。忘记密码仍要收取并验证重置码，成功重置可证明邮箱归属。管理员提升继续检查邮箱验证。

## 本地复现

先在仓库根目录启动 `postgres-test` 和 `mailpit`，再进入 `backend/` 执行。

```bash
uv run python tests/run_pg.py --env-file .env.test.example -- uv run pytest -q tests/auth/test_registration_verification.py
```

在 `frontend/` 运行[浏览器测试](../../frontend/README.md#检查与构建)，观察上面的状态变化。

```bash
npm run test:e2e -- auth-skeleton.spec.ts
```

## 理解检查

邮箱唯一性在哪里保证？注册成功为什么还要登录？哪一步证明邮箱归属？
