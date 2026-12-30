# MealNote 用户端

独立的移动优先 React 应用。入口见 [App.tsx](src/App.tsx)，业务边界见[前端架构](ARCHITECTURE.md)，页面与交互规则见 [H5 设计规范](../docs/ui/h5-design-guidelines.md)。

## 本地运行

在 `frontend/` 执行，使用 Node.js 22.12 以上版本。已用[一键启动](../dev.py)时无需再开 Vite。

```bash
npm ci
npm run dev
```

打开 [用户端](http://127.0.0.1:5178/)。默认通过同源 `/api` 代理到本机 8000 端口。联调可设置 `VITE_DEV_API_PROXY_TARGET`。生产构建使用 `VITE_API_BASE_URL`，可留空走同源、使用站内路径或明确的 HTTPS 地址。浏览器变量不能放密钥。

| 页面 | 代码入口 | 关键行为 |
|---|---|---|
| 分析 | [agent](src/features/agent/README.md) | 图文输入、追问、报告更正和确认保存 |
| 记录 | [records](src/features/records/README.md) | 确认统计时区后读取摄入、历史、趋势和周复盘 |
| 计划 | [plans](src/features/plans/README.md) | 复核资料与偏好、生成、调整、查看版本、逐餐记入或撤销 |
| 我的 | [账号](src/auth/README.md) · [偏好](src/features/memory/README.md) | 管理资料与目标、记忆和会话 |

## 检查与构建

```bash
npm run lint
npm run typecheck
npm test
npm run verify:production-bundle
```

单独构建用 `npm run build`。浏览器测试还需要后端和管理端依赖、Docker 及 Playwright Chromium。首次安装浏览器可用 `npm exec -- playwright install chromium`。下列示例给测试服务分配独立端口，避免占用日常开发进程。

```bash
export E2E_FRONTEND_PORT=5182 E2E_BACKEND_PORT=8002 E2E_RECORDS_ADMIN_FRONTEND_PORT=5185
npm run test:e2e -- agent.spec.ts safe-stream-progress.spec.ts
npm run test:e2e -- plans.spec.ts error-recovery.spec.ts
npm run test:e2e -- records-dashboard.spec.ts
npm run test:e2e -- --config playwright.clarification.config.ts
```

分析、计划和记录看板用例各自初始化首位管理员，按上面的分组逐条运行。[常规浏览器测试](playwright.config.ts)与[追问专项](playwright.clarification.config.ts)分别准备隔离环境。不要与共用测试库的其他任务并行。涉及真实模型准确度时另看[评测边界](../backend/evals/README.md)。视觉基线有独立的[审批记录](tests/e2e/h5-visual.spec.ts-snapshots/README.md)。
