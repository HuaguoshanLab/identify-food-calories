# 13 局部调整餐单

用户希望午餐换清淡一些。已经选定的早餐、晚餐要维持原样，避免重新生成整天。

在午餐卡点「换一换」，选「清淡一些」，再点「确认更换午餐」。[MealSwapForm](../../frontend/src/features/plans/components/MealSwapForm.tsx) 也支持换一份或填写自定义要求。选择要求和取消都不会提交。整份餐单下方仍可输入文字调整。

两种入口都由 [PlanPage](../../frontend/src/features/plans/components/PlanPage.tsx) 的 `submitAdjustment` 发送给原会话。服务端确认完成后，页面更新变动的餐卡和版本。如果没找到合适的替换，页面保留原餐单并说明原因。浏览器用例 [plans.spec.ts](../../frontend/tests/e2e/plans.spec.ts) 使用测试模型验证取消、确认、相邻餐次不变和历史回看。真实模型可能返回不符合要求的方案。

## 请求经过哪些步骤

```text
调整描述 → 锁定餐次 → 生成替代方案 → 校验整天 → 新版本
```

## 跟着代码走

1. [DietPlanningGraph._apply_adjustment](../../backend/app/agent/graph.py) 识别要换的餐次和要求。`_suggest` 带上其余餐次已有的营养数据。[DeepSeek 提示](../../backend/app/providers/reasoning/deepseek.py) 要求模型扣除这些数据后搭配新餐，清淡换餐还需采用少油、淡调味的做法，并在口味字段标明「清淡」。
2. [build_plan](../../backend/app/agent/tools.py) 只接受所请求的餐次，拒绝重复菜品、未满足清淡要求或违反排除项的方案。其他餐次直接沿用。
3. 后端重新检查整天的营养约束，通过后形成 [新版本](feature-plan-archive.md)。

## 换一种输入

同一次提交重试复用原请求，新的换餐意图使用新请求键。失败不改历史版本。

## 本地复现

从 backend 目录执行，先启动 postgres-test 和 mailpit。

```bash
uv run python tests/run_pg.py --env-file .env.test.example -- uv run pytest -q tests/integration/test_diet_planning_agent_api.py
```

## 理解检查

如何防止早餐被改动？重复点击与第二次主动换餐如何区分？新餐单失败后哪里能找到原版本？

按上文函数出现的顺序阅读。测试使用隔离 PostgreSQL 与模拟模型，只验证业务流程和约束，不能证明真实模型精度。
