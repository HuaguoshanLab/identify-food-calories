# Admin Frontend

## 职责

`admin-frontend/` 是 MealNote Admin 的独立 React 应用，包含登录、无权限、运行概览、运行审计、模型服务、操作审计、管理员管理和角色管理。模型服务展示文字理解和图片识别，管理员可修改未来的文字模型策略，图片服务由服务端配置。

它不是用户 H5 的扩展：不得导入 `frontend/src`、不得向用户 H5 注册后台路由，也不得读取数据库或服务端源码。所有数据只能通过公开的 `/api/v1/admin/*` HTTP 合约取得；最终授权始终由后端读取 PostgreSQL 当前角色决定。

后台保留概览、运行审计、模型配置、操作审计、用户和角色管理。旧食物库、菜谱和向量页面地址跳回概览。

## 允许依赖

- React、TypeScript、Vite、React Router 和 TanStack Query：独立 SPA、路由与服务端状态。
- Tailwind CSS、官方 shadcn/Base UI registry、Lucide：后台视觉原语；不得增加第二套组件库或图表库。
- React Hook Form、Zod：表单体验和 HTTP DTO 运行时校验；FastAPI 仍是输入与权限的权威。
- Vitest、Testing Library、MSW、Playwright：组件、公开 API 合约与真实浏览器路径验证。

禁止依赖 `frontend/src`、后端 Python 模块、数据库客户端、服务端密钥、Provider SDK 或 Next.js 运行时。access token 仅可位于运行时内存，refresh token 只能由 HttpOnly Cookie 承载。

## 安装与构建

```bash
cd admin-frontend
npm ci
npm test
npm run typecheck
VITE_ADMIN_API_BASE_URL=/api/v1/admin npm run build
npm run test:e2e -- admin-management.spec.ts
npm run test:e2e -- runtime-policy.spec.ts
npm run test:e2e -- retired-routes.spec.ts
```

开发服务器固定在 `127.0.0.1:5179`，将 `/api/v1/admin` 及登录必须的公开 `/api/v1/auth`、`/api/v1/users` 代理到显式配置的本地后端目标。生产构建必须提供 `VITE_ADMIN_API_BASE_URL`：它只能是 `/api/v1/admin`（或其子路径）或路径同样以 `/api/v1/admin` 开头的 HTTPS URL。缺失、非 HTTPS、协议相对 URL 或越出 admin API 边界的值都会让构建失败；公开认证仍使用同源 `/api/v1`，不存在面向用户 H5 领域 API 的静默回退。

前端路由和可见性只改善体验。每一个真实请求仍由后端 `/api/v1/admin/*` 从 PostgreSQL 读取当前角色并执行 RBAC；前端不能保存、伪造或替代该授权判断。

浏览器测试需本机 Docker。每个 spec 单独启动，使用隔离的 `food_agent_e2e_test` 库、Mailpit 和模拟模型。默认端口为后端 8003、用户端 5183、后台 5184。首次授权走项目 CLI，后续操作使用公开界面和接口。

### 常用操作

- 按 Ctrl / ⌘ + K 查找页面，用回车前往第一个匹配项。标签栏用左右方向键切换页面。
- 概览支持近 24 小时、7 天和 30 天。点击失败率可按相同 UTC 区间查看失败记录。两张审计表更改筛选后均从第一页开始。
- 变更文字模型策略或账号角色时填写原因并确认。提交后可在操作审计中核对版本、角色或预算。

## 文件索引

| 路径 | 职责 |
|---|---|
| `README.md` | 目录职责、允许依赖与文件索引 |
| `AGENTS.md` | 管理后台局部实现、安全、测试和文档约束 |
| `ARCHITECTURE.md` | 独立后台的模块地图、依赖方向、新代码落点与变更门禁 |
| `src/` | 独立 SPA 入口、认证运行时、全局样式和共享测试 setup；目录索引见 `src/README.md`。 |
| `tests/` | 后台浏览器级跨栈验收；只能通过真实产品页面和公开 `/api/v1/admin/*` API 建立证据，目录索引见 `tests/README.md`。 |
| `package.json` / `package-lock.json` | 已审计直接依赖、脚本与可复现 npm 安装锁 |
| `vite.config.ts` | 独立端口、开发代理与生产 admin API fail-closed 校验 |
| `playwright.config.ts` | 独占端口、受保护 backend、双 Vite preview、readiness 与 SIGTERM cleanup 的后台 E2E runner。 |
| `tsconfig*.json` / `vite-env.d.ts` | 应用与 Vite 配置的严格 TypeScript project references、初始环境类型锚点 |
| `tailwind.config.ts` / `postcss.config.js` | 后台语义 token 与 Tailwind 构建适配 |
| `components.json` | 官方 shadcn Base UI registry 的受限生成配置 |
| `src/auth/` | 公开登录、只驻留内存的 access token、probe guard 与 Query cache 清理 |
| `src/features/runs/` / `src/features/audit/` | 最小运行诊断和 append-only 审计读取 UI |

## 后续变更

涉及接口变更时，先在所属 feature 定义严格 API 合约，再实现页面并按[项目规则](../AGENTS.md)验证受影响的路径。
