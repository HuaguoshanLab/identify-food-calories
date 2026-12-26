# MealNote 管理后台

管理后台是独立的 React 应用。通过公开认证接口恢复身份，业务请求走 `/api/v1/admin/*`，每个操作由后端检查当前角色。详见[后台架构](ARCHITECTURE.md)和[权限与审计](../docs/learning/feature-admin-permissions.md)。

## 本地运行

使用 Node.js 22.12 以上版本，在 `admin-frontend/` 执行。已用[一键启动](../dev.py)时无需重复启动。

```bash
npm ci
npm run dev
```

打开[管理后台](http://127.0.0.1:5179/)。本机管理员的创建条件和密码来源见[后端初始化](../backend/README.md#首次初始化)。开发代理仅转发 `/api/v1/admin`、`/api/v1/auth` 和 `/api/v1/users`，默认目标为本地 8000 端口，可用 `VITE_ADMIN_API_PROXY_TARGET` 覆盖。

## 常用操作

| 入口 | 作用 |
|---|---|
| [运行概览](src/features/overview/README.md)与[运行审计](src/features/runs/README.md) | 从时间范围内的失败率进入同一时段的运行列表，查看安全诊断 |
| [模型服务](src/features/config/README.md) | 核对文字与图片服务，确认未来文字调用的模型、价格和预算 |
| [操作审计](src/features/audit/README.md) | 查看管理员操作、原因及经筛选的变更字段 |
| [管理员管理与角色](src/features/system/README.md) | 查找账号、核对角色及变更影响 |

Ctrl 或 ⌘ 加 K 查找页面。旧食物库、菜谱和向量管理入口已移除，旧地址由[路由](src/App.tsx)重定向到概览。

## 测试与构建

```bash
npm run typecheck
npm test
VITE_ADMIN_API_BASE_URL=/api/v1/admin npm run verify:production-bundle
```

生产构建必须指定 `VITE_ADMIN_API_BASE_URL`。使用 `/api/v1/admin` 或其子路径，也可使用路径满足相同条件的 HTTPS 地址。单独构建可将上面的 `verify:production-bundle` 换成 `build`。

[浏览器测试](playwright.config.ts)需要 Docker、后端和用户端依赖及 Playwright Chromium。测试使用隔离数据库和模拟模型，依次执行，避免与其他测试共享库的重置过程冲突。

```bash
npm run test:e2e -- admin-management.spec.ts
npm run test:e2e -- runtime-policy.spec.ts
npm run test:e2e -- retired-routes.spec.ts
```
