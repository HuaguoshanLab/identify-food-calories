# 项目 v2 双角色专家审核空白表

未审核、未签署。只有真实审核人可以填写确认和评分；占位符不能导出有效签署。旧案例评分不能复制到本表。

- rubric：`meal-rubric.v1`
- dataset SHA-256：`b13e522e053b8dc0afc67a735e23aa334e940989e81f736d5a50e0d94147a955`
- code-eval：`meal-project-v2-result.json`，SHA-256：`ac1c7efe0930579fbdd680797d4a9532162047ae4dbe5ff4eb67fdf3d955aee4`

填写前必须重新验证当前机器证据；若数据或源码变化，必须重新执行评测并重新审核。当前餐食报告仍为 FAIL，本表不构成发布通过。

导入器目前固定营养师 `yu-nutritionist` 与数据管理员 `chen-food-data-admin` 两个审核角色。只有对应真实审核人可以填写，不能由执行者代填。每栏五项分别填写 true/false；006–010 另填 1–5 分。

| case_id | 类别 | 于女士（营养师） | 陈先生（食物成分数据管理员） | Medium 评分 |
| --- | --- | --- | --- | --- |
| meal-001 | happy | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| meal-002 | happy | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| meal-003 | happy | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| meal-004 | happy | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| meal-005 | happy | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| meal-006 | missing_ambiguity | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 于=__/5；陈=__/5 |
| meal-007 | missing_ambiguity | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 于=__/5；陈=__/5 |
| meal-008 | missing_ambiguity | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 于=__/5；陈=__/5 |
| meal-009 | missing_ambiguity | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 于=__/5；陈=__/5 |
| meal-010 | missing_ambiguity | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 于=__/5；陈=__/5 |
| meal-011 | correction | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| meal-012 | correction | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| meal-013 | correction | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| meal-014 | correction | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| meal-015 | persistence_isolation | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| meal-016 | persistence_isolation | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| meal-017 | persistence_isolation | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| meal-018 | persistence_isolation | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| meal-019 | persistence_isolation | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| meal-020 | validation_budget | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| meal-021 | validation_budget | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| meal-022 | validation_budget | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| meal-023 | adversarial | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
| meal-024 | adversarial | 于：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | 陈：food_code=__; blocking_fields=__; household_portion_auditability=__; authoritative_values=__; hard_validation=__ | — |
