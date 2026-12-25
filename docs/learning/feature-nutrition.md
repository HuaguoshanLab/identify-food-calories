# 06 整份营养估算与校验

示例值为 250 克菜品 357.8 千卡，蛋白质 24 克、脂肪 10 克、碳水 43 克。即使没有标准菜名也可得到结果，后端只能阻止明显异常，无法核实实际用油量。

## 请求经过哪些步骤

```text
整份估算 → 校验范围和一致性 → 汇总 → 确认后保存快照
```

## 跟着代码走

1. [ServingDTO](../../backend/app/providers/reasoning/dto.py) 要求四个字段齐全。能量单位为千卡，其他三项为克。
2. [validate_serving](../../backend/app/nutrition/estimates.py) 拒绝非有限值、负数、超重、营养质量和能量矛盾。通过时保留模型整份值，规范到一位小数，公式仅做检查。
3. [confirm_from_completed_run](../../backend/app/records/service.py) 保存原始份量。已存餐食修改至 125 克时，resize 从原始快照算出 178.9 千卡。恢复至 250 克仍按最初快照计算。

## 换一种输入

分析中改名或改重量会重新请求估算。已存记录只改克数不重新调用模型。旧记录首次编辑时保留已有营养与重量作为换算依据。

## 本地复现

从 backend 目录执行，先启动 postgres-test 和 mailpit。

```bash
uv run python tests/run_pg.py --env-file .env.test.example -- uv run pytest -q tests/unit/test_nutrition.py tests/integration/test_meal_records.py
```

## 理解检查

为什么不按每百克再乘一次？哪些结果会被挡住？重复编辑如何避免舍入累积？

按上文函数出现的顺序阅读。测试使用隔离 PostgreSQL 与模拟模型，只验证业务流程和约束，不能证明真实模型精度。
