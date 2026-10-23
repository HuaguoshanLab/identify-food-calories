# 餐食追问与工具拒绝修复验收

日期：2026-10-22。范围：缺做法、缺可食部、确定性校验 BLOCK 三项失败，不涉及模型/营养目录/计算公式变更。

## 业务修改

- `backend/app/agent/graph.py`：缺做法/可食部在检索前追问；同一项多字段逐个回答，未回答字段保留。答案非法仍等待，已回答字段不再重复问。
- 做法答案提供明确食物名称并重新检索，不把一句做法自动变成目录身份；可食部按用户实际食用克数计算，不推算去骨比例。
- BLOCK 和其他不可用校验结果进入失败终止；清除旧报告、保留安全工具动作摘要，不再追问重量。计算 ASK 仍按原合同追问。
- `backend/app/agent/service.py`：公开文本回复支持两种新追问，重量统一经过既有单位/范围校验。
- `frontend/src/features/agent/components/AnalyzePage.tsx`：增加对应输入控件，仍提交现有公开 input API。Graph 与账本新运行版本均为 `meal-agent-graph.v3`。

## 不变的评测合同

本轮未修改 `backend/evals/cases.json`、预期或评测器 Python 文件。与修复前报告逐字节 SHA-256 核对一致：

```text
cases.json SHA-256:
e135fce0270e5322a5338b974b3522b1881d2eafced6ce0822b340459dd5d084
```

固定评测：餐食 25/25、视觉流程 8/8、检索 30/30，合计 **63/63 PASS**。原 `meal-preparation`、`meal-edible`、`meal-validation-block` 均通过。当前本地机器报告写 `/tmp/agent-clarification-fixed.json`；临时文件不作为长期签署，复验必须重新生成并验证当前源码 hash。

## 自动化证据

- 新增 `backend/tests/unit/test_meal_clarification_failures.py`：修复前 10 项复现失败；修复后 12 项通过，额外覆盖同项多字段、非法答案后继续、修正中 BLOCK 清除旧报告。
- 完整后端：1095 passed；后续定向图/重量/恢复测试 100 passed；Ruff、MyPy 通过。仅有既有弃用警告。
- 前端：206 passed，类型检查、构建与生产 bundle 检查通过；ESLint 无错误，保留原 React Hook Form `watch()` 兼容性警告。
- `npm run test:e2e -- --config playwright.clarification.config.ts`：3 passed，复跑亦通过。专项配置已加入 CI 浏览器矩阵。
- E2E 使用实际注册/邮箱验证/登录、公开 Agent API 和真实 PostgreSQL，模型观察与 BLOCK 故障通过仅允许测试库启动的 `backend/tests/agent/serve_clarification.py` 提供。测试初始管理员和运行准入通过现有管理 CLI 准备，没有伪造 token 或直接写业务库。

## 内置浏览器实际交互

访问 `http://127.0.0.1:5197/login`，使用上述 E2E 已实际注册的普通测试账号登录，再走 `/app/analyze`：

1. 做法缺失：页面显示名称补充控件；刷新后仍等待，补充目录名称后生成 180g、297.0 kcal 报告。
2. 可食部缺失：页面显示实际食用重量控件；`100kg` 被公开 API 拒绝，输入保留可编辑；改为 `0.12kg` 后报告使用 120g、198.0 kcal。
3. 校验 BLOCK：页面显示“本次餐食分析未完成”，没有重量追问或旧营养报告。

以上是实际页面/API/存储流程验证，模型理解与工具拒绝输入是合成测试条件。截图保存在本轮临时目录；临时前后端服务已关闭，未保存餐食记录，未调用真实模型。

## 边界与回滚

未评估真实模型识别率、真实图片、真实 embedding 效果、生产部署或新样本的独立人工标注。已有发布阻断条件不因此解除。

没有数据库迁移。需要回滚时恢复本次 Graph、Service 和前端代码；不要通过修改标签、删除测试或放宽评测门禁回滚。
