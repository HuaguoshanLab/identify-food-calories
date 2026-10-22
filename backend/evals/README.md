# 项目评测集 v2

`evals/` 保存不含真实用户数据的合成回归集、执行器和机器证据。2026-10-21 按当前产品合同重新生成三个数据集，旧用例内容已替换；案例 schema 与 hash 链已随新基线更新。当前入口按餐食、图片和菜品检索命名。

| 数据集 | 数量 | 版本与覆盖 |
|---|---:|---|
| [餐食 Agent](meal-cases.jsonl) | 24 | `meal-case.v2`：5 正常、5 信息不足/目录外、4 纠正、5 持久化/隔离、3 非法输入/工具/预算、2 对抗输入 |
| [图片回放](vision-cases.jsonl) | 16 | `vision-case.v2`：单菜、多菜、部分重量缺失、目录外、高低置信度、拒绝/过期、故障、有限重试、删除协议回放 |
| [菜品检索](food_search/cases.jsonl) | 30 | `food_search-case.v2`：精确名称/受控别名、名称/地域/同类关联、资格过滤、歧义、无结果、故障降级、重复运行稳定性 |

## 新基线依据

业务依据是 [产品合同](../../docs/product.md)、`app/agent/graph.py`、`app/agent/service.py` 与营养工具公开 DTO。餐食正常案例只引用已提交 `fdc-seed-v1-rice-fist-v1.json` 中真实存在的 ID、受控别名与每 100g 数值。期望营养总量由参考数据独立计算，不调用待测 Graph，也不读取评测结果。

新版明确修正旧基线的合同错误：

- “一碗”没有可审计换算时应追问，不能列为必定成功的正常案例。
- `鸡蛋` 不自动等同于 `水煮蛋`；正常别名案例使用目录真实收录的 `boiled egg`。
- 报告校验使用公开的 `waiting_input`、问题字段、未计入项、来源与营养总量。旧 `warnings` 字段并不存在于餐食报告；不再用缺失的虚构字段阻断所有用例，未计入项与待确认问题的保护仍保留。
- 失败/预算终止允许无报告；正常与等待态必须有报告。`limit_reached` 是明确终止状态，不能同时被设为预期和禁止结果。
- 持久化恢复先真实进入缺重量中断，再读取 PostgreSQL checkpoint、补充重量；连续纠正检查 60g 中间态。
- 纠正 payload 使用服务实际合同 `name` / `grams` / `exclude`；排除项不得计入总量，并在未计入项中披露。未受影响食物保留已有计算结果。
- 检索资格案例交由真实 SQL Repository 排除失格项，执行器不预先清空结果冒充过滤成功。候选允许包含其他合格食物，但不得自动选中模糊结果。

这属于用户明确要求的**新基线替换**。新旧通过率不可直接比较；旧机器报告、专家签署和 Judge 分数全部不适用于新集，不能修改它们的 hash 来复用。无运行或测试用途的历史产物已删除。5 份仍被合同测试使用的历史文件移至 [tests/fixtures/eval_history](../tests/fixtures/eval_history/README.md)，原始字节不变，不能作为新版本发布结果。发布阈值未降低，单例业务断言失败仍使餐食评测整体 FAIL。

## 生成与漂移检查

[build_project_datasets.py](build_project_datasets.py) 保存可审查的场景声明与独立预期。它不依赖任何模型观测输出，默认只检查静态 JSONL 是否与声明一致。

```bash
cd backend
.venv/bin/python evals/build_project_datasets.py
# 仅在明确批准更换基线或迁移协议时执行；正常评测不要重新生成预期。
.venv/bin/python evals/build_project_datasets.py --write
.venv/bin/python -m pytest tests/unit/test_project_datasets.py tests/unit/test_eval_dataset.py -q
```

JSONL 使用顺序固定的 SHA-256 hash 链。修改输入、预期、版本、顺序或父 hash 均会失效；餐食校验器另拒绝相互矛盾的预期、营养数值泄漏到 Provider fixture、缺失业务依据等错误。

## 执行与评分

```bash
cd backend
.venv/bin/python tests/run_pg.py --env-file .env.test.example -- \
  .venv/bin/python evals/evaluate_meal.py run-code-eval \
  --dataset evals/meal-cases.jsonl --output evals/meal-project-v2-result.json
.venv/bin/python evals/evaluate_meal.py verify-code-eval \
  --dataset evals/meal-cases.jsonl --result evals/meal-project-v2-result.json
.venv/bin/python evals/evaluate_vision.py \
  --dataset evals/vision-cases.jsonl --output evals/vision-project-v2-result.json
.venv/bin/python tests/run_pg.py --env-file .env.test.example -- \
  .venv/bin/python evals/food_search/evaluate.py --output evals/food_search/release.json
```

餐食执行器读取 `input.provider_fixture`，从不读取 `expected`；真实运行 AgentService、Graph、确定性营养工具、PostgreSQL 事件账本与 Checkpointer。它验证跨用户访问拒绝、幂等无重执行、持久化游标回放，以及实际 checkpoint 写入后模拟进程退出的租约回收。

`raw_operations` 保留准备阶段和执行阶段逐次调用；`trace` 是本次执行各阶段首次出现的顺序。`ledger_events` 来自真实账本，仅对同义事件名做版本化投影。不会补造事件。报告、轨迹、事件、食物 ID/克数、参考营养总量、场景证据和禁止行为分别评分；验证器重新计算所有断言、汇总、决定及源码 hash。图片目录宏平均 precision/recall 只统计有正向目标的案例，等待态与无答案案例仍逐条校验行为；不会把空目标算成召回成功。Critical 100%、High 至少 95%，且每条业务用例必须通过。FAIL 返回 1，合同损坏返回 2。

格式适配只包含等值有限十进制克数、免责声明末尾标点/空白，以及真实记录的 item ID 与名称对照。不会猜测食物 ID、把缺失字段当默认值或覆盖业务结果。

## 证据边界

这 70 条是**合成回归集**。它们没有人工审核的真实图片、真实用户问题相关性标注或独立真实模型输出，不能用来宣称识别准确率或生产检索 Recall@3。

- 餐食集使用 Fake Provider；注入攻击案例只验证确定性数值不被绕过，医疗案例只验证脚本拒绝后的安全失败流程，不证明真实模型安全能力。
- 图片集只运行 Fake Vision 的 DTO/回放合同。图片拒绝、过期与删除标记是合成输入，报告明确 `real_image_lifecycle_evaluated=false`，不构成真实解码、上传和删除证据。
- 检索集使用隔离的合成目录发布记录、关系证据与固定 Fake embedding，真实执行 PostgreSQL SQL、服务及两条 Graph 入口，验证机制与一致性；不证明 DashScope 的语义召回质量。
- 持久化游标回放不等同于 HTTP/浏览器 SSE 验收，餐食报告明确 `sse_transport_evaluated=false`。

本目录的 Langfuse 导出只作可选实验镜像，不是业务真相或发布权威。导出入口与隐私字段限制见 [检索评测说明](food_search/README.md)。本地生成与验证不会调用付费模型，也不会自动发布到 Langfuse。

## 文件清理边界

此目录只保留新版数据/报告、执行器、校验 schema，以及仍可使用的 Promptfoo 配置和安全执行脚本。专家审核表已重置为新版未填写模板；Promptfoo 默认读取 `meal-project-v2-result.json`。付费 Judge 仍须当次授权，当前清理不会运行模型或生成专家签署。

`__pycache__/` 是 Python 自动生成的缓存，可以删除，后续运行会再次产生；它不属于评测数据。

## 命名迁移与兼容边界

执行器采用 `evaluate_meal.py`、`meal_runner.py`、`release_meal.py`、`evaluate_vision.py` 和 `food_search/`。数据入口为 `meal-cases.jsonl`、`vision-cases.jsonl` 与 `food_search/cases.jsonl`；CI 为 `.github/workflows/food-search-evaluation.yml`。代码导入、后台激活入口、测试和文档均使用新路径，不保留旧模块跳转壳。

2026-10-22 进一步迁移当前评测协议：case ID 统一为 `meal-001`、`vision-001`、`food_search-001`；原阶段前缀的评测、评分、rubric、runner、事件投影及 Promptfoo 版本标识同步改为业务前缀，版本数字保留。检索案例 schema 从 `retrieval-case.v2` 改为 `food_search-case.v2`。这属于协议身份变更，不是效果提升或新业务基线：70 条案例的输入、预期、顺序、目录/检索/embedding 身份、评分断言和发布阈值保持不变。JSONL 的 case ID/schema 及 hash 链因此改变，必须用声明生成器重建。

当前校验器只接受新协议，拒绝旧 case ID、报告版本和 rubric；没有在线自动改写旧证据的兼容入口。历史签署和 Judge 分数不适用于新协议，必须重新审核和执行；未填写的专家模板仅更新协议及新机器证据 hash，不填确认或分数。测试只在内存或临时目录中适配历史形状，不能将其输出用作真实签署。

原始操作中的 `phase=setup/case` 表示真实执行阶段，继续保留。历史夹具不改名、不改内容；已有向量空间的模型、适配器和检索策略身份保持不变。

源码路径和内容变化后必须重新执行评测生成报告，不能修改旧报告的 hash 冒充新证据。回滚协议迁移时应整体恢复生成器、数据集、校验器、Schema、配置、模板、测试及匹配报告，不可混用新旧协议；若源码或数据重新变化，再执行评测生成报告。无需变更数据库 schema。

新 Langfuse 实验使用 `food_search.frozen_case` 和 `food_search.<断言名>`。30 天留存工具同时精确查询新名称与历史 `phase063.frozen_case`，兼容旧记录，不扩大到在线业务 trace。本次仅进行本地合成验证，不发布或清理真实 Langfuse 数据。

## 协议迁移验证（2026-10-22）

`tests/unit/test_eval_protocol_migration.py` 固定迁移前剔除协议字段后的三组内容指纹，验证业务输入与预期没有变化，并验证重建哈希也不能绕过旧协议拒绝。定向合同测试继续覆盖哈希篡改、业务断言、旧版本拒绝、未签署模板及历史证据隔离。

已执行 140 项定向合同测试、`tests/integration/test_native_code_eval.py` 的 2 项真实 PostgreSQL 集成测试，全部通过；评测与修改测试文件的 Ruff 检查、数据生成漂移检查及三份报告的当前数据/源码 hash 校验通过。此变更不涉及产品页面，未执行浏览器验收或全量后端测试。

本轮重新执行餐食、图片和检索评测：餐食仍为 FAIL（Critical/High 均 100%，业务断言通过率 87.5%；失败案例 `meal-007`、`meal-008`、`meal-021`），图片合成回放与检索评测为 PASS。迁移前后判定与逐例断言一致；不修复已有业务失败、不降低门禁。未执行真实模型、付费 Judge、专家审核或 Langfuse 发布。
