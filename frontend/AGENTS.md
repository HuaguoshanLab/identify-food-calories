# Frontend Development Guidelines

以下是[项目规则](../AGENTS.md)在本应用的补充。

## Architecture

- 这是独立 React + TypeScript + Vite SPA，不得引入 Next.js 或后端运行时代码。
- 只依赖 FastAPI 的公开 `/api/v1` 合约；不得读取数据库、服务端密钥或内部模型。
- 服务端状态由 TanStack Query 管理，表单由 React Hook Form + Zod 校验。
- access token 只能保存在运行时内存；refresh token 只能由 HttpOnly Cookie 管理。
- 按[前端架构](ARCHITECTURE.md)组织代码，禁止无所有者的全局 `utils/`、`services/`、`hooks/` 和 `types/` 目录。
- `App.tsx` 只登记和组合路由；`layouts/` 只管理页面壳；业务代码归入 `features/<feature>/`，认证代码归入 `auth/`，非领域“我的”内容归入 `app/`。
- feature 之间默认隔离。禁止导入其他 feature 的组件、内部状态或私有类型；唯一允许的跨 feature 依赖是具名公开 `api/` 边界，并且必须在相关 README 中登记原因。

## Testing

- 用户可见行为使用 Vitest、Testing Library 与 MSW。
- 关键跨栈流程使用 Playwright；测试必须自行启动和清理所需进程。
- 不得把真实模型或云服务调用放入 PR 测试。

## H5 界面

- 按 [H5 设计规范](../docs/ui/h5-design-guidelines.md) 的相关章节实现和验收。保留四 Tab、页面壳、唯一滚动区、安全区、语义色、触控尺寸及可访问性约束。
- 可复用样式优先沉淀为 token 和基础组件。
