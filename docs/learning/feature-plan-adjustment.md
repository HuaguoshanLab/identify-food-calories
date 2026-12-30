# 局部调整餐单

[返回功能学习总目录](README.md)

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

## 恢复旧版换餐会话

仅说「换清淡一些」时，当前流程仍会让用户选早餐、午餐或晚餐。旧版流程还可能停在食物目录选项或具体菜谱上。目录下线后无法校验这些选项，继续提交会让用户一直等在原地。

[检查点读取](../../backend/app/agent/state.py)兼容旧版空候选字段，新的检查点不再写入。[会话接口](../../backend/app/agent/api.py)先检查属于当前用户和本次运行的报告事件，避免把早期计划误交给餐食分析流程。过期选择在快照中显示为已失效，旧页面继续提交返回 `409 PLAN_CHOICE_EXPIRED`。不创建新运行，不重写原餐单和已确认的记餐。用户可以主动重新生成。

[恢复测试](../../backend/tests/unit/test_diet_planning_graph.py)覆盖旧检查点、失效选择和未知字段拒绝。[页面测试](../../frontend/src/features/plans/components/PlanPage.test.tsx)使用历史响应样例，检查三餐保留、选项不显示、没有自动提交。

## 本地复现

先在仓库根目录启动 `postgres-test` 和 `mailpit`，再进入 `backend/` 执行。

```bash
uv run python tests/run_pg.py --env-file .env.test.example -- uv run pytest -q tests/integration/test_diet_planning_agent_api.py
```

## 理解检查

如何防止早餐被改动？重复点击与第二次主动换餐如何区分？新餐单失败后哪里能找到原版本？
