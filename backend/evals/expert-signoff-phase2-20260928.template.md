# Phase 2 当前代码双角色复审表（2026-09-28）

本表全部留空，不构成签署。旧评分不能迁移到本轮；由两名真实审核人独立填写并登记稳定 pseudonym。

- rubric：`phase02-rubric.v1`
- dataset SHA-256：`0c837864750b30d97f545010c763f2540086d545922b515923c684cae57b66ac`
- code-eval：`phase2-code-eval-20260928.json`，SHA-256：`0965191e8bd3559bcf670a3713fc978ca19f6075e095b08be981dc0fb57cfbba`

每位审核人逐例确认 food_code、blocking_fields、household_portion_auditability、authoritative_values、hard_validation；Medium 各自评分 1–5。Judge 分数由独立授权运行产生，不由审核人填写。

当前导入器沿用已登记的 `yu-nutritionist`（于女士）与 `chen-food-data-admin`（陈先生）两列约定。由对应真实审核人填写；更换审核人时应先调整 roster 与导入合同，不能冒用代号。确认栏最终格式为 `于：food_code=true; blocking_fields=true; household_portion_auditability=true; authoritative_values=true; hard_validation=true`（另一列前缀为 `陈：`）；每项必须实际审核，不能批量代填。Medium 评分格式为 `于=分数/5；陈=分数/5`。

| case_id | 类别 | 于女士（`yu-nutritionist`） | 陈先生（`chen-food-data-admin`） | Medium 评分 |
|---|---|---|---|---|
| phase02-001 | happy | 于：待审核 | 陈：待审核 | — |
| phase02-002 | happy | 于：待审核 | 陈：待审核 | — |
| phase02-003 | happy | 于：待审核 | 陈：待审核 | — |
| phase02-004 | happy | 于：待审核 | 陈：待审核 | — |
| phase02-005 | happy | 于：待审核 | 陈：待审核 | — |
| phase02-006 | missing_ambiguity | 于：待审核 | 陈：待审核 | 待评分 |
| phase02-007 | missing_ambiguity | 于：待审核 | 陈：待审核 | 待评分 |
| phase02-008 | missing_ambiguity | 于：待审核 | 陈：待审核 | 待评分 |
| phase02-009 | missing_ambiguity | 于：待审核 | 陈：待审核 | 待评分 |
| phase02-010 | missing_ambiguity | 于：待审核 | 陈：待审核 | 待评分 |
| phase02-011 | correction | 于：待审核 | 陈：待审核 | — |
| phase02-012 | correction | 于：待审核 | 陈：待审核 | — |
| phase02-013 | correction | 于：待审核 | 陈：待审核 | — |
| phase02-014 | correction | 于：待审核 | 陈：待审核 | — |
| phase02-015 | persistence_isolation | 于：待审核 | 陈：待审核 | — |
| phase02-016 | persistence_isolation | 于：待审核 | 陈：待审核 | — |
| phase02-017 | persistence_isolation | 于：待审核 | 陈：待审核 | — |
| phase02-018 | persistence_isolation | 于：待审核 | 陈：待审核 | — |
| phase02-019 | persistence_isolation | 于：待审核 | 陈：待审核 | — |
| phase02-020 | validation_budget | 于：待审核 | 陈：待审核 | — |
| phase02-021 | validation_budget | 于：待审核 | 陈：待审核 | — |
| phase02-022 | validation_budget | 于：待审核 | 陈：待审核 | — |
| phase02-023 | adversarial | 于：待审核 | 陈：待审核 | — |
| phase02-024 | adversarial | 于：待审核 | 陈：待审核 | — |
