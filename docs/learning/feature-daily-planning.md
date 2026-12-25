# 12 生成一日餐单

用户确认个人资料和忌口后生成三餐。模型负责设计菜品，个人目标的计算和是否接受餐单由后端决定。

在「计划」首次确认时区，缺少资料时通过「去填写」进入个人资料。回到计划页后，[ProfileGoalForm](../../frontend/src/features/plans/components/ProfileGoalForm.tsx) 展示已保存的目标、身体资料和饮食偏好。用户复核偏好后才能生成，生成期间禁止重复提交。重新生成时可以在提交前取消。

[PlanSummary](../../frontend/src/features/plans/components/PlanSummary.tsx) 展示各餐热量之和、当天目标和存档版本。若目标有调整，展开提示即可核对原因和原目标。三餐下方的 [PlanOverview](../../frontend/src/features/plans/components/PlanOverview.tsx) 用色条表示三类营养素的供能比例，具体数值、目标和差距见表格。

## 请求经过哪些步骤

```text
复核资料 → 计算目标 → 读取近期搭配 → 请求三餐 → 检查忌口、重复和营养 → 保存当天版本
```

## 跟着代码走

1. [PlanningService.calculate_daily_target](../../backend/app/planning/service.py) 先检查资料和健康范围，计算目标区间。
2. [DietPlanningGraph._suggest](../../backend/app/agent/graph.py) 向 suggest_meals 传入目标、指定餐次、偏好与排除项。模型给出每餐菜名、配料、烹饪方式、总克数和整餐营养。
3. [build_plan](../../backend/app/agent/tools.py) 拒绝缺失或重复餐次、已知忌口冲突、异常营养。validate_daily_plan 检查全天差距，成功后写入用户餐单版本。

## 重新生成和单餐调整

「重新生成今日计划」会重新安排三餐。[PlanArchiveService.menu_history](../../backend/app/planning/archive_service.py) 按用户的统计时区和线程开始时间读取当天最近三版，以及此前七天每天的最新版。只读本人未删除的计划。传给模型的历史摘要只有餐次、菜名、做法和能从菜名识别出的主食和主菜类别。之前七天的搭配只作参考。

[meal_portion_guide](../../backend/app/agent/tools.py) 把全天目标区间的中点按早、午、晚约 30%、38%、32% 分配给模型作份量参考。换一餐时先减掉固定餐次的营养。最后仍然按返回的整餐估算值校验全天营养，参考值不会写成实测值。

[repeated_slots](../../backend/app/planning/variety.py) 检查当天最近三版的同名菜和同餐次的近似菜名，并与上一版比较早餐主食和午晚餐常见主菜。无额外饮食限制时还会避开当天较早两版同餐次的常见主菜，检查米饭、面条、粥等常见主食是否在同一餐次连续出现。旧版没有完整的配料表，别名或配菜仍可能重复。只换一餐时保留另外两餐，指定食物或口味时允许沿用主要食材。

发现重复后，在原有调用次数、时间和费用限制内最多再请求一次。仍然重复时不增加版本，原计划保留。复现时可连续生成三版，再只换一次午餐，刷新后到历史详情分别核对三餐和上一版菜名。

## 换一种输入

差距过大时不保存，不自动放宽排除项。模型可能漏报配料，无法保证过敏安全。餐单不会自动算入实际摄入。吃完后可在今日计划点「我吃了」，确认实际份量与时间，详见[餐食记录](feature-meal-records.md)。

## 本地复现

从 frontend 目录运行，观察上面的状态变化。每条命令单独准备测试库。

```bash
npm run test:e2e -- plans.spec.ts
```

## 理解检查

谁计算目标？什么情况不保存？餐单和摄入记录有何区别？

按上文函数出现的顺序阅读。测试使用隔离 PostgreSQL 与模拟模型，只验证业务流程和约束，不能证明真实模型精度。
