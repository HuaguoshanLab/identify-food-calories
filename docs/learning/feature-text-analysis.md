# 文字餐食分析

[返回功能学习总目录](README.md)

例如输入“米饭 150 克”。模型若已给出这 150 克的营养，就可以直接校验，不需要根据每百克再乘 1.5。

## 请求经过哪些步骤

```text
文字 → 解析食物和整份数值 → 缺项追问或补估 → 校验汇总 → 用户确认保存
```

## 跟着代码走

1. [DeepSeekReasoningModelProvider.parse_meal](../../backend/app/providers/reasoning/deepseek.py) 请求结构化数据。首轮解析与补估共用 `SERVING_INSTRUCTIONS`，保留生重、熟重、干重等条件。普通餐食以实际食用状态为准，不额外添加未说明的油和配菜。[ParsedMealItemDTO](../../backend/app/providers/reasoning/dto.py) 检查名称、重量及可选的 nutrition。
2. [MealAnalysisGraph._meal_parse_node](../../backend/app/agent/graph.py) 把可用数据放入图状态。`_prepared_food_name` 连接做法和食物，例如“水煮”和“煮蛋”合为“水煮蛋”。`_resolve` 只将仍需估算且有重量或份量线索的项目批量发给 `estimate_foods`，要求响应标识与请求一一对应。
3. [validate_serving](../../backend/app/nutrition/estimates.py) 校验实际份量，`_build_report` 汇总并标记 AI 估算。分析阶段不写正式餐食。

## 换一种输入

输入“水煮蛋一个，米饭120克，牛奶一杯”时，模型按常见大小估算鸡蛋和牛奶的可食重量。页面将这两项标为估算重量，米饭使用明确写出的 120 克。不同杯型、碗型和做法会影响结果，保存前可修正克重。

`_text_meal_items` 按食物核对原句中的重量。模型返回的重量与明确重量不符时，旧营养值随之失效。若解析时只拿到“一个”这类份量，`_resolve` 会在已有的调用预算内批量补估，不维护固定份量表。补估仍没有合理结果时再追问。只写“米饭”没有说明吃了多少，可以在追问时回答“半碗”。模型对个别食物明确返回空估算时报告列为未计入。标识错乱或数值不合理时停止，不返回误导性总量。

在「调整食物」里把“鸡胸肉”补充成“清煎鸡胸肉”，并核对重量。应用后只重新估算这一项。仅改已校验项目的重量时，从[最初的份量换算](feature-nutrition.md)。文字修正同时匹配多项时，用按项调整选中正确的一份。

## 本地复现

先在仓库根目录启动 `postgres-test` 和 `mailpit`，再进入 `backend/` 执行。

```bash
uv run python tests/run_pg.py --env-file .env.test.example -- uv run pytest -q tests/unit/test_nutrition.py tests/integration/test_agent_vertical.py
```

## 理解检查

什么情况下只需一次模型调用？初次解析用错重量与用户事后改重有何区别？未计入与零热量有什么区别？

另运行 `uv run pytest -q tests/unit/test_text_servings.py` 检查明确重量优先、日常份量、追问恢复和修正。测试验证流程与标识，不能证明营养估算精度。
