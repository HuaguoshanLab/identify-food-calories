# 项目 v2 双角色专家审核空白表

未审核、未签署。只有真实审核人可以填写确认和评分；占位符不能导出有效签署。旧案例评分不能复制到本表。

- rubric：`phase02-rubric.v1`
- dataset SHA-256：`908ce9b90be1d25d2e8e4e56772833d66b1a5b2c3fd96b5ed34d2c60a1a98cb5`
- code-eval：`meal-project-v2-result.json`，SHA-256：`a2304750638b34154ee325e99449541105c56e9391c1e2836ebdd74ae9ad49b8`

填写前必须重新验证当前机器证据；若数据或源码变化，必须重新执行评测并重新审核。当前餐食报告仍为 FAIL，本表不构成发布通过。

导入器目前固定营养师 `yu-nutritionist` 与数据管理员 `chen-food-data-admin` 两个审核角色。只有对应真实审核人可以填写，不能由执行者代填。每栏五项分别填写 true/false；006–010 另填 1–5 分。

| case_id | 类别 | 于女士（营养师） | 陈先生（食物成分数据管理员） | Medium 评分 |
| --- | --- | --- | --- | --- |
| phase02-001 | happy | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| phase02-002 | happy | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| phase02-003 | happy | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| phase02-004 | happy | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| phase02-005 | happy | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| phase02-006 | missing_ambiguity | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 于=__/5；陈=__/5 |
| phase02-007 | missing_ambiguity | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 于=__/5；陈=__/5 |
| phase02-008 | missing_ambiguity | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 于=__/5；陈=__/5 |
| phase02-009 | missing_ambiguity | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 于=__/5；陈=__/5 |
| phase02-010 | missing_ambiguity | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 于=__/5；陈=__/5 |
| phase02-011 | correction | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| phase02-012 | correction | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| phase02-013 | correction | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| phase02-014 | correction | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| phase02-015 | persistence_isolation | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| phase02-016 | persistence_isolation | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| phase02-017 | persistence_isolation | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| phase02-018 | persistence_isolation | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| phase02-019 | persistence_isolation | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| phase02-020 | validation_budget | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| phase02-021 | validation_budget | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| phase02-022 | validation_budget | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| phase02-023 | adversarial | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| phase02-024 | adversarial | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
