# Agent 评测

评测回答两个问题：当前 Agent 是否符合业务合同，修改后是否退化。用例以当前 Graph、Provider DTO、确定性营养工具和检索服务为依据，不以模型输出反推预期。

## 数据与判定

[cases.json](cases.json) 是统一回归入口：25 条餐食、8 条视觉流程、30 条检索，共 63 条。每条都有 `user_input`（用户输入）、`scenario`（场景）、`expected`（预期）和 `criteria`（判定标准）。`execution` 只提供执行条件和 Fake 观察，不包含营养答案；运行器只接收此字段。预期营养值在编写时按提交的目录参考数据独立计算，运行评测不会重写标签。

| 检查面 | 实际判定 |
|---|---|
| 食物检索 | 精确匹配资格、相关候选 Top 3、Recall@3、MRR@3、失格排除、两图与工具语义一致、降级及排序稳定 |
| 业务流程 | 缺重量/做法/可食部追问、补充恢复、连续纠正、身份更正、排除项、检查点重开、租约回收、幂等、跨用户拒绝 |
| 结果可信 | 目录身份和克数逐项匹配、四项营养总量、来源及计算规则、估重标记、未计入项、部分报告和免责声明 |
| 异常终止 | 校验工具 BLOCK、模型预算、永久故障、有限重试、连续超时、结果未知不重试 |

任何一条业务断言失败都使整体 FAIL；不以均分掩盖危险失败。没有正向检索标签的用例不计入 Recall/MRR 分母。比较器逐项比较断言，已失败用例中新出现的退化也会被发现。

餐食执行真实 `AgentService → MealAnalysisGraph → PostgreSQL 营养工具/Checkpointer`。视觉用例将合成观察送入真实视觉节点、检索、计算和中断流程，使用内存 Checkpointer；没有真实图片。检索复用 [索引激活安全合同](food_search/README.md) 的真实 PostgreSQL 运行器，保留其原子激活约束，并从图工具返回顺序计算排名，不能用排序后的 ID 列表冒充排名。

这些是**合成流程回归**。它们不证明真实图片识别、上传/解码/删除、真实 embedding 语义质量、HTTP SSE 传输或真实模型抗注入能力。原有对应分层测试仍保留。规划完整餐单、长期记忆、周回顾等领域继续由 `tests/planning/`、`tests/memory/`、`tests/evals/test_weekly_review_eval.py` 覆盖，本套不冒称全产品覆盖。

## 本地与 CI

```bash
cd backend
# 不连接数据库，不读取模型密钥。
uv run python -m evals.run check
uv run python -m evals.run check --dataset evals/model-cases.json
uv run pytest tests/unit/test_agent_evaluation.py -q

# 仅连接 tests/run_pg.py 校验的本机独立 PostgreSQL 测试库；需先启动 postgres-test。
uv run python tests/run_pg.py --env-file .env.test.example -- \
  uv run python -m evals.run run --report /tmp/agent-evaluation.json
uv run python -m evals.run verify --report /tmp/agent-evaluation.json

# 同一数据集、同一 Provider 模式的前后版本；基线允许旧业务源码。
uv run python -m evals.run compare \
  --baseline /tmp/before.json --report /tmp/agent-evaluation.json
```

`quality.yml` 在完整后端测试后执行此回归门禁，业务失败会拦住 CI。`food-search-evaluation.yml` 继续维护索引激活门禁。报告写临时目录，CI 不上传/提交报告。

退出码：`0` 通过，`1` 业务失败/退化/验收被阻断，`2` 协议、配置、过期证据或执行前置条件错误。每条报告保留实际观察、逐项断言和失败 ID，便于定位原因。校验器重新评分，不信任报告里的 PASS；报告绑定数据、源码、提示词、Provider、目录与依赖锁文件 hash。源码或数据变化必须重跑。Hash 用于发现漂移，不是数字签名，不能证明不可信第三方提供的报告真实执行过。

## 真实模型：采集与隔离回放

[model-cases.json](model-cases.json) 保留原始 8 条文字候选草案；2026-10-23 用户在当前对话明确审核通过后，创建了[审核版](model-cases-reviewed.json)。两者的 `cases` 完全相同，只新增审核状态及绑定原样本 hash 的审核记录；不是生产用户样本，也不宣称专家认证。它没有 Fake Provider fixture，不可走 Fake 模式冒充模型结果。

2026-10-23 的[审核工作簿](../../outputs/01a1619c-74b5-7320-aa9e-142f37ee354c/真实评测待审核-2026-10-23.xlsx)整理了原始 8 条文字样本、[30 条检索标注草案](retrieval-review-draft.json)及 24 项目录参考。填写审核结论、审核人、标注依据和修订意见；检索还需确认相关集合是否完整。草案只绑定仓库参考目录，尚未绑定真实运行的活动目录/索引，也没有真实检索质量运行器；不能从它生成真实召回率或准确率。文字原始预期与判定标准没有修改，检索草案没有替换现有冻结回归。

上段记录审核前的缺口。审核后已完成下文的参考目录、真实向量与 PostgreSQL 回放绑定；生产活动索引仍未验收。不能把审核前的缺口误读为当前没有参考目录运行器。

本轮已批准文字预算 USD 0.10、最多 16 次 HTTP 请求（含重试），Embedding 预算 CNY 1.00；[人工审核授权](review-approval-2026-10-23.json)记录原始确认文字和审核表 hash。[审核清单](../../docs/verification/2026-10-23-evaluation-review-manifest.json)保留运行前检查历史。采集器在构建配置或 Provider 前拒绝 `independent_draft`，只有审核记录与样本 hash 一致的 `independently_reviewed` 数据可进入付费路径。原始草案和合成回归均未修改。

真实模型采集与测试进程分开：本地环境通过现有 DeepSeek Provider 采集结构化解析结果，再在独立测试库中回放相同观察，执行真实图和营养工具。这个流程评估文字理解与其后续结果，不评估实时 HTTP/模型端到端时延。当前模型不负责数值计算。

以下命令会产生模型费用，只有明确选择运行才调用；日常本地/CI 从不自动运行。密钥和价格只从未提交的环境变量提供，采集要求 `APP_ENV=local`、`REASONING_PROVIDER_MODE=deepseek` 及生产适配器要求的模型/价格版本。不得在 `APP_ENV=test` 中绕过 factory 的 Fake 隔离。

```bash
# 在已完成独立审核并配置上述环境的 backend 目录；以下是本轮批准限额。
uv run python -m evals.run capture --allow-paid \
  --dataset evals/model-cases-reviewed.json \
  --max-requests 16 --max-cost-usd 0.10 --output /tmp/model-capture.json

uv run python tests/run_pg.py --env-file .env.test.example -- \
  uv run python -m evals.run run --dataset evals/model-cases-reviewed.json \
  --responses /tmp/model-capture.json --report /tmp/model-evaluation.json
uv run python -m evals.run verify --dataset evals/model-cases-reviewed.json \
  --report /tmp/model-evaluation.json
```

采集逐次限制真实 HTTP 请求（含适配器重试），按请求字节数加协议余量保守预留费用，禁止超过本轮额度后再发请求。预留金额是保守估计，供应商最终账单仍以实际计费为准。报告只保存结构化 DTO 和安全元数据；不保存供应商原文或思维链。捕获的失败在回放中终止，不编造成功重试。数据或源码变化后必须重新采集。

## 真实检索：固定目录与索引回放

[retrieval-cases.json](retrieval-cases.json) 是用户审核通过的 30 条检索标签副本；`cases` 与原始草案完全相同。`retrieval_contracts.py` 校验审核 hash、24 项参考目录的原始字节和所有相关性 ID；索引计划只读取目录，不读取预期标签，完整覆盖 94 个规范名及受控别名。

付费采集只在 `APP_ENV=local`、DashScope 模式下执行，固定 `text-embedding-v4 / 1024 / dashscope-text-embedding-v4-1024.v1`。逐次 HTTP 请求（含重试）在发出前预留完整单次费用上限，本轮总额最多 CNY 1.00，同时继续使用生产适配器的 PostgreSQL 共享费用账本。私有采集文件以 0600 创建，逐批保留部分结果，已有文件拒绝覆盖；文件含向量，仅供本机回放，不上传或提交。失败记录供应商安全错误码，不保存原文。

回放通过数据库 guard，只连接独立测试 PostgreSQL。它按参考目录完整发布 24 项食物，在外层回滚事务中隔离其他目录，以真实捕获的文档向量写入 94 个索引名称，并校验 pgvector float32 内容 hash。查询仍走生产 `NutritionService` 和 `SqlAlchemyHybridFoodSearchRepository`；查询向量使用对应真实采集结果。报告绑定目录、名称清单、模型/维度/适配器、索引内容、发布 ID 到参考 ID 的映射和采集文件 hash。结束后全部回滚，**不创建生产索引激活批准，也不证明业务库当前活动索引的质量**。

```bash
# 在 backend 中先加载未提交 .env，显式选择付费采集；文件必须是新路径。
uv run --env-file .env python -m evals.retrieval_run capture --allow-paid \
  --max-cost-cny 1.00 --capture /tmp/private-retrieval-capture.json
uv run python tests/run_pg.py --env-file .env.test.example -- \
  uv run python -m evals.retrieval_run run --capture /tmp/private-retrieval-capture.json \
  --report /tmp/real-retrieval-report.json
uv run python -m evals.retrieval_run verify --capture /tmp/private-retrieval-capture.json \
  --report /tmp/real-retrieval-report.json
uv run --env-file ../.env.langfuse python -m evals.retrieval_run publish --publish-langfuse \
  --capture /tmp/private-retrieval-capture.json --report /tmp/real-retrieval-report.json
# 直接入口回放不证明两条 Agent 图一致；展示层单独澄清，原评分不变。
uv run --env-file ../.env.langfuse python -m scripts.langfuse_eval_display --allow-update \
  --capture /tmp/private-retrieval-capture.json --report /tmp/real-retrieval-report.json \
  --audit /tmp/real-retrieval-display-audit.json
```

评分复用原有的 PASS/ASK、明确排除项、候选上限、相关目标 Top 3 和排名判定。Recall/MRR 仍只统计有正向标签的用例；真实向量调用失败也会使该用例失败，不通过静默降级伪装正常。报告按精确通道与非精确通道另外列出样本数和召回率，避免大量精确匹配掩盖向量表现。没有完整穷尽相关性标注，仍不计算 Precision@3。回放指标不包含在线端到端时延，向量或价格版本漂移必须重新验证。

共享评分器的 `flow_semantics` 比较本轮实际存在的入口投影；真实检索报告只有 `direct`，因此它不是“两图一致性”的证据。展示校正脚本保留此断言 ID 和原状态，仅把中文名称澄清为“已执行入口的投影一致性（仅直接入口）”，并在 Output 显式标出两图未评测。展示脚本 hash 独立记录，不改写捕获证据或评测源码 hash，也不需要为文案重新付费调用。原合成门禁仍真实执行工具和两图并比较结果。

本机发布时应设置 `NO_PROXY=127.0.0.1,localhost,::1`；当前机器另通过客户端注入关闭 SDK HTTP 代理后完成上传。3.x 的 Run Item 创建不会按 Item 自动去重，部分上传后不能直接重复整轮发布；应先回读覆盖，只恢复缺少的关联，或严格绑定本次报告 hash 清理失败上传副本后重建。业务报告的 FAIL 不能作为删除依据。本轮只清理重试副本，最终 30/8 条真实结果和原 63 条 Fake 运行分开保留。

## 发布前验收

首先由独立审核者在运行真实模型前核对标签和样本来源。审核完成后将数据集 `evidence` 改为 `independently_reviewed`，填写 `review.reviewer`、`review.label_source`、`review.reviewed_cases_sha256`。后者是 `contracts.digest([case.model_dump(mode="json") for case in dataset.cases])`。这只是可追溯的审核记录，不是自动生成专家签署；任何标签变化都要求重新审核。

```bash
uv run python -m evals.run acceptance \
  --regression /tmp/agent-evaluation.json --model /tmp/model-evaluation.json \
  --model-dataset evals/model-cases-reviewed.json
# 仅评估文字理解及后续餐食链路时，可显式使用 --scope text-agent。
```

默认 `full-agent`：合成回归、真实文字模型、独立标签审核都必须通过；该门禁尚未接入下面的新真实检索报告，也仍缺真实图片和生产活动目录/索引验收，因此明确返回 BLOCKED。`text-agent` 仅能证明文字餐食链路验收。不能把任何局部 PASS 写成全产品上线通过。2026-10-23 的实际采集、业务失败、费用和上传回读见[本轮运行证据](../../docs/verification/2026-10-23-real-evaluation.json)。

### 检索身份约束修复后复测（2026-10-23）

保留原轮 27/30 作为基线，冻结标签、预期、评分器和阈值不变。修复规范名/别名中的豆腐类型、完整菜品、肉类部位及做法约束，在融合截取前三项前过滤，回读时再次校验；精确与旧查询路径也接入相同规则。新增 34 项身份约束单测，完整后端 1163 项通过，Ruff/MyPy 通过，冻结回归 63/63。

预算内重新采集后，真实检索 30/30，非精确子集 10/10；原失败 `015/028/029` 的排除断言均通过，没有新增断言退化。Recall@3 和 MRR@3 仍为 1.0（26 条正向，其中非精确 6 条），检索决策正确率仍为 100%。真实文字 8/8，食物与克数、营养总量准确率均为 100%（各 6 条）。目录、文档向量和实际使用的 10 个查询向量内容前后相同，结果改善来自业务过滤。

**残余业务问题：嫩豆腐仍返回土豆、黑豆候选。** 该负向标签只明确排除硬豆腐，没有穷尽无关候选；现有规则保留未知属性候选的追问流程，没有完整的基础食物类别约束。30/30 只表示原断言通过，不表示全部候选准确，不计算 Precision@3，也不构成上线通过。不得把此残余问题写成已修复。

新增结果在相同真实 Dataset 中分别创建新 Run，旧真实结果及 Fake Run 保留，38 条 Trace 的中文 NUMERIC Score、Input/Output、逐项断言经公开 API 回读，内置浏览器完成前后对比。累计文字请求 16/16，费用保守预留 USD 0.0464844/0.10、Embedding CNY 0.80/1.00；已知估算费用不含原轮超时的不确定账单。报告、对比链接、失败原因、残余问题与预算见[修复复验记录](../../docs/verification/2026-10-23-retrieval-identity-fix.json)。

### 基础类别修复与本地回归（2026-10-24）

`food-identity-qualifiers.v2` 为已识别类别的查询要求目录名称证据，先排除土豆、黑豆等跨类别候选，再判定豆腐软硬。没有合适豆腐时返回空候选 ASK，通用豆腐仍只能作为待确认候选。新测试覆盖两种召回通道、全部关系标签、错误精确别名、旧查询、回读期间类别变化、前三项过滤顺序，以及真实 pgvector 邻居排名；合成向量仅验证程序流程。

同时修复通道观测错误：`match.channel` 表示实际召回证据来源，与过滤后的候选数量分开。原本无召回证据记为 `none`，已召回但全被身份过滤仍记为 `text+vector`；降级仍记为 `text`。冻结运行器从服务的通道与降级标记投影 `exact/hybrid/none/text_fallback`，缺失、未知或矛盾证据直接拒绝。它不读取预期来生成通道，也不再用最终空列表猜通道。冻结案例、合成目录、原断言表达式、阈值与校验器均保持不变；源码变化后必须在独立测试库实际重建 `food_search/release.json`，不能补写旧 hash。

本地修复阶段未调用付费 Provider、未上传新的真实结果。2026-10-23 的真实报告是历史证据，不能当作当前 v2 的真实质量结论；旧采集仍受源码漂移检查保护。预算提案与本地证据见[本地验证记录](../../docs/verification/2026-10-24-food-base-category.json)，后续获批执行见下一节。

实际本地结果：新增 69 项回归覆盖，完整后端 **1232 passed**，冻结 Agent 回归 **63/63 PASS**，真实 PostgreSQL 定向测试 **13/13**，Ruff 与 MyPy 通过；旧真实检索、文字采集均因源码过期被拒绝。预算提案为本轮 Embedding CNY 0.60（40 次常规请求，最多 60 次含重试）、文字 USD 0.05（8 次常规请求，最多 16 次含重试）；文字累计金额上限仍可保持 USD 0.10，只需增加 16 次请求授权，Embedding 累计上限需由 CNY 1.00 增至 1.40，即追加 CNY 0.40。以上是保护上限，不是预估账单；未获得确认前不运行。

### 获批后的真实复验（2026-10-24）

用户[明确批准](../../docs/verification/2026-10-24-real-evaluation-approval.json)后，以同一 v2 源码、原冻结标签重新采集并回放：检索 **30/30**、非精确子集 **10/10**、文字 **8/8**，全部原断言无退化；Recall@3/MRR@3 仍为 1.0（26 条正向），食物与克数、营养总量准确率各为 100%（各 6 条）。指标与上一轮相同，不能宣称召回率提升。

嫩豆腐专项核查：上一轮候选是土豆、黑豆，本轮候选为空且动作 ASK，未自动选择食物；硬豆腐也没有出现。目录、文档向量和实际使用的 10 个查询向量前后内容相同。专项检查单独保存，不改原冻结分数或扩张 Precision 口径。新增 30/8 条 Trace 分别进入原真实 Dataset 的新 Run，两轮历史真实 Run 及原 Fake Run 均保留；公开 API 核验全部新 Trace，内置浏览器确认该用例的前后 Output。

本轮实际发出 40 次向量、8 次文字推理请求。牛肉末查询向量预取发生一次超时，实际业务走精确通道，未使用失败向量；业务用例通过，但采集告警及费用不确定性保留。DeepSeek 实际返回 5918 输入 Token（4096 缓存命中）、440 输出 Token，按请求时的周末/缓存费率计算为 USD 0.000549588；Provider 原峰值保守口径为 USD 0.0023034。Embedding 已返回 usage 的 39 次请求共 470 Token，已知费用 CNY 0.000235；超时那次没有 usage，不假定免费。正式逐笔账单尚未核对，完整实际扣费总额未确认。Langfuse 镜像 Trace 的 `$0.00` 不是这些真实采集费用。

本轮费用预留 USD 0.0232422、CNY 0.40；累计预留 USD 0.0697266/0.10、CNY 1.20/1.40，文字累计推理请求 24/32，均未超限。完整指标、专项检查、失败告警、用量费用、截图和对比链接见[真实复验记录](../../docs/verification/2026-10-24-real-evaluation.json)。仍仅证明固定 24 项参考目录的直接检索入口，不是生产索引、真实图片、两图真实检索一致性或全产品上线验收。

## Langfuse

Langfuse 只镜像本地评测器已经算出的结果，成功与失败都可导出；它不负责决定通过与否。先配置未提交的 Langfuse 环境变量，再显式执行：

```bash
uv run --env-file ../.env.langfuse python -m evals.run publish \
  --report /tmp/agent-evaluation.json --publish-langfuse
```

默认命令只发布 Trace、核心数值分数和不含业务载荷的判定详情，不上传输入或实际结果。需要在 Datasets 中查看用户输入、预期、实际输出和版本比较时，增加 `--as-dataset`：

```bash
uv run --env-file ../.env.langfuse python -m evals.run publish \
  --report /tmp/agent-evaluation.json --publish-langfuse --as-dataset
```

Dataset 导出接受合成 Fake 回归，或已独立审核的真实文字模型采集/回放；两者使用不同 Dataset 与 Run 前缀。发布前先复核报告、重新评分并检查源码 hash；过期证据、未审核文字标签或缺少真实采集 hash 的报告不能作为真实结果上传。每条 Item 包含评测输入、场景、预期和判定标准，Run Item 关联安全投影后的实际输出和以下核心数值分数，不再为逐项断言创建 BOOLEAN Score。Fake Trace 名称为“评测 · 业务类型 · 场景 [用例 ID]”，例如“评测 · 餐食分析 · 缺做法先追问 [meal-preparation]”；真实文字 Trace 以“真实文字评测”开头。Input 保留评测输入、历史输入和补充/纠正参数；Output 的 `evaluation.checks` 保留每条原始断言 ID、中文名称和通过状态，`failures` 给出失败原因及能核实的预期/实际值，`summary` 汇总失败数量。底层运行器只记录布尔断言时，明确说明证据不足，不编造数值或根因。Trace 总览与根 Observation 写入相同的 Input/Output，完整预期仍单独放在 Dataset 的 Expected Output。Fake fixture、用户资料、图片、密钥和思维链不上传。

| 类型 | Dataset 前缀 | Run 前缀 | 可证明的范围 |
|---|---|---|---|
| 合成回归 | `food-agent/` | `fake-` | Fake Provider 下的流程与确定性工具合同 |
| 独立审核真实文字回放 | `food-agent/real-text/` | `real-text-replay-` | 真实文字解析及隔离回放后的食物、克数与营养结果 |
| 独立审核真实检索回放 | `food-agent/real-retrieval/` | `real-retrieval-replay-` | 真实 Embedding 与固定 24 项参考目录在 PostgreSQL 中的检索效果 |

真实文字数据只有餐食用例，因此不导出 Recall@3、MRR@3 或检索决策正确率。真实检索使用上面的独立标签、真实采集和目录/索引绑定流程；两类结果各自复核后分别发布，不能拿合成检索分数补齐真实指标。

| Langfuse 分数名称 | 本地指标 ID | 统计口径 | 当前样本数 |
|---|---|---|---:|
| 用例通过率 | `case_pass_rate` | 全部业务断言均通过的用例比例 | 63 |
| 召回率@3 | `recall_at_3` | 每例正向目标在前 3 个候选中的召回比例，再对用例取均值 | 20 |
| 倒数排名均值@3 | `mrr_at_3` | 首个相关候选排名的倒数均值，前 3 未命中记 0 | 20 |
| 检索决策正确率 | `retrieval_action_accuracy` | 检索 PASS/ASK 动作符合预期的比例 | 30 |
| 食物与克数准确率 | `food_and_grams_accuracy` | 食物身份和克数全部符合预期的用例比例 | 20 |
| 营养总量准确率 | `nutrition_totals_accuracy` | 四项营养总量全部符合原判定标准的用例比例 | 20 |

没有正向目标的检索用例不参与 Recall/MRR；没有预期食物的追问/终止用例不参与食物与营养准确率。每项分母也保存在 Run Metadata 的 `sample_count`。当前相关性标签不是穷尽标注，因此不计算 Precision@3，也不把“用例通过率”称为真实模型准确率。单项均分不会放宽“任何业务断言失败即 FAIL”的门禁。

Dataset 名称绑定数据版本与 hash，Run 名称绑定源码和证据 hash；相同数据集上的不同运行可在 Runs 页比较。Item 与 Score 使用稳定 ID。当前固定 Langfuse Server 3.63.0，而 SDK 为 4.14；`langfuse_v3.py` 使用 3.x 公开 Dataset API 适配其响应，追踪和评分仍用 SDK。升级服务端时须重新核验，不套用最新 4.x Dataset API。导出生成的 Trace 耗时和费用只描述镜像写入，不能用于评估 Agent 执行时延或模型费用。

2026-10-22 当前[运行结果](http://127.0.0.1:3001/project/cmu0phvxm0006pg06tu4ngmev/datasets/cmvj4vur30001o206n0aw0z9g/runs/cmvj67br100leo206rotk7e0h)为 63/63 PASS，六项指标均值均为 1.0；这仅是合成流程回归结果。发布合同与评测协议测试 41 项通过，Ruff 通过；公开 API 逐条确认 63 条 Trace 只包含适用的中文 NUMERIC Score，Trace/根 Observation 的 Input、Output 一致，所有原始断言均完整保留。未调用付费模型，未改变预期、判定器或指标分母。

Dataset 评测 Trace 的稳定操作标识保存在 Metadata 的 `operation.name=agent.evaluation_case`，显示名称按业务场景区分。旧检索留存工具只覆盖原检索实验，**不清理新实验**；按所用 Langfuse 环境单独配置保留策略。

原 Dataset 保留并更新 Item；经用户授权替换旧评测运行和 Trace。清理范围绑定本项目、该合成数据集 hash 与已知旧运行的 Trace ID，发布器不会自动删除业务记录。Langfuse 删除是异步任务，应通过公开 API 回读确认；批量删除避免逐条任务受服务端限速而长时间排队。

本轮通过公开 API 确认 127 个已知旧评测 Trace ID 均返回 404，Dataset 只剩当前一次运行。为完成旧任务清理，将仅覆盖这些 ID 的重复删除任务合并成一次批量任务，未改服务端限速。真实浏览器确认 `food_search-020` 的评分区只有两项适用的中文数值指标，14 项原始断言在 Output 中完整保留。

## 重建与保护替代

本轮删除旧餐食/视觉 schema、生成器、报告、历史夹具、Promptfoo/Judge、专家签署和相关协议测试；删除前端无关的 Promptfoo 依赖与后端 CI 对 Node 的依赖。不再让旧签署或旧分数参与发布。

新的替代保护在 `tests/unit/test_agent_evaluation.py`：错误输入/营养泄漏/矛盾标签拒绝、错误数值/状态/来源/预算拒绝、报告篡改与旧协议拒绝、逐断言退化检测、独立审核阻断、费用与隐私边界。`tests/integration/test_native_code_eval.py` 真实执行 63 条用例，验证检查点、恢复与评分。索引激活评测及其测试原样保留，原有业务测试未删除，也未放宽原业务门禁。新旧数据集与通过率不可直接比较。

## 重建时的验证（修复前，2026-10-22）

- 最终完整后端测试：1083 passed；前端类型检查及 204 项单测通过；后端 Ruff、MyPy 通过。首轮因本机代理/SMTP 配置失败的 5 项，在使用 CI 同等 SMTP 配置和本机 `NO_PROXY` 后重跑及全量复跑均通过。
- 最终回归：60/63，通过的餐食 22/25、视觉流程 8/8、检索 30/30。报告复核通过协议/哈希检查并重新得到业务 `FAIL`（退出码 1）；相同报告比较无退化。
- `meal-preparation` / `meal-edible`：预期追问做法/可食部，实际被当成目录外项并输出完成的部分报告。
- `meal-validation-block`：预期安全失败终止，实际等待用户补重量。三项均会阻断新 CI 评测门禁，修复事项见 [待办](../../docs/backlog.md)。
- 合成检索正向案例 Recall@3 / MRR@3 均为 1.0，只证明固定 Fake embedding 与合成目录上的机制，不是生产检索效果。
- 未调用真实付费模型，未完成独立人工标注审核，未发布 Langfuse。无产品页面变化，未进行浏览器验收。

## 业务修复后复验（2026-10-22）

固定 63 条数据、预期、判定器均未修改，修复 Graph 对缺做法/可食部的追问与恢复，以及校验 BLOCK 终止后，回归为 **63/63 PASS**。三项原失败均通过；完整后端 1095 项、前端 206 项、3 条真实 API/浏览器 E2E 通过，内置浏览器也完成实际补充交互。具体 hash、输入恢复与未覆盖边界见 [验收记录](../../docs/verification/2026-10-22-meal-clarification-fix.md)。这仍是 Fake 流程验证，不改变独立标注与真实模型发布验收的要求。
