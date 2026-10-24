# 05 菜品检索：精确命中直接用，相似候选先确认

[返回功能学习总目录](README.md)

把用户的菜名对应到受控营养目录。唯一精确匹配可直接使用；文字相似或语义相近时返回候选供确认。

## 1. 先看一个实际例子

小林输入一个与目录不完全相同的菜名。系统先尝试唯一精确匹配，没有时才给出相似候选；小林选好后，再确认当前版本仍能计算。

这个例子贯穿下面的执行过程。示例数据用于理解代码，不是线上测量或真实模型效果证明。

## 2. 为什么需要这样实现

用户叫法与目录名称可能不同，但“听起来像”不代表营养相同。检索负责缩小范围，不能把最像的条目强行当成用户吃过的菜。

## 3. 一张图看懂全过程

```mermaid
flowchart TD
    N0["输入菜名"]
    N1["先查规范名称或别名"]
    N0 --> N1
    N2["精确查询：唯一即返回；同名多个先确认；无结果再查相似"]
    N1 --> N2
    N3["排除身份冲突，合并去重并重查资格与身份"]
    N2 --> N3
    N4["返回最多三个候选"]
    N3 --> N4
    N5["用户确认 ID 和版本后重读计算"]
    N4 --> N5
```

图展示主线，失败与追问分支在第 5 节对照阅读。

## 4. 跟着这个例子读代码

以下为当前源码的连续节选，省略外围处理，不能单独运行。每一步都说明调用位置和数据去向。

### 4.1 先找唯一精确条目

**收到什么**

查询已规范化，且本次已装配混合检索依赖。若依赖未装配，前面的代码走 legacy_search。

**代码在哪里**

[backend/app/nutrition/service.py](../../backend/app/nutrition/service.py) 的 `NutritionService.search_food_catalog`。

```python
exact_matches = [
    food
    for food in self._search_repository.find_current_qualified_exact(
        normalized_query=normalized_query
    )
    if matches_food_identity(normalized_query, food)
]
if len(exact_matches) == 1:
    return self._trace_result(
        self._pass_exact(request, exact_matches[0]),
        channel="exact",
        fallback_code="none",
        started_at=time.monotonic(),
    )
```

**为什么这样写**

精确查询同时覆盖初始导入目录和当前合格的后台发布目录。名称或受控别名唯一命中时，不必调用 Embedding；多个合格来源同名时直接要求用户确认，不用相似度替用户选来源。确认后还会重新检查该 ID 和版本是否仍然合格。

**处理后变成什么，交给谁**

唯一命中直接返回 PASS 和条目。本例假设没有精确结果，继续文字与向量通道。

> 语法小注：`len(...) == 1` 强调唯一，不是只要查到一条以上就使用第一条。

### 4.2 用文字和向量找候选

**收到什么**

菜名没有精确解决，已有规范化查询文字。

**代码在哪里**

[backend/app/nutrition/service.py](../../backend/app/nutrition/service.py) 的 `NutritionService.search_food_catalog`。

```python
embedding = await asyncio.wait_for(
    self._embedding_provider.embed(
        EmbeddingRequest(
            names=(normalized_query,),
            text_type="query",
            model_alias="hybrid-food-query-v1",
        )
    ),
    timeout=EMBEDDING_TIMEOUT_SECONDS,
)
query_vector = tuple(embedding.vectors[0].values)
vector_evidence = self._search_repository.find_vector_candidates(
    query_vector=query_vector, limit=SEMANTIC_RECALL_LIMIT
)
```

**为什么这样写**

先取得文字候选，再让 Embedding 将查询编码为数值特征，去数据库检索相近向量。向量接近只是候选证据，不是证明吃过这道菜。

**处理后变成什么，交给谁**

得到两组候选证据，交给融合排序。超时等已分类问题可保留文字结果，但非临时 Provider 错误并非全部被吞掉。

> 语法小注：`asyncio.wait_for` 限制等待；query_vector 只在本次调用内使用。

### 4.3 排除身份冲突，重读后返回 ASK

**收到什么**

融合函数收到文本与向量证据；某条目录可能在此期间被管理员撤销。

**代码在哪里**

[backend/app/nutrition/service.py](../../backend/app/nutrition/service.py) 的 `NutritionService.search_food_catalog`。

```python
compatible = [
    hit for hit in [*text_evidence, *vector_evidence]
    if matches_food_identity(normalized_query, hit.food, relation=hit.relation)
]
fused = fuse_food_search_evidence(compatible)
rematerialized = tuple(
    self._current_candidate(candidate, food)
    for candidate in fused.candidates
    if (
        food := self._search_repository.get_current_qualified_food(
            food_id=candidate.food_id,
            catalog_version=candidate.catalog_version,
        )
    )
    is not None and matches_food_identity(
        normalized_query, food, relation=candidate.relation
    )
)
result = FoodSearchResult(
    action=NutritionAction.ASK,
    query=request.query,
    candidates=rematerialized,
    safe_message="请从候选食物中选择最符合的一项。"
    if rematerialized
    else "目录中没有可直接计算的匹配项，请更换名称或排除该项。",
)
```

**为什么这样写**

先按 [food_identity.py](../../backend/app/nutrition/food_identity.py) 的 `food-identity-qualifiers.v2` 检查基础类别，再检查类型、部位和做法。类别词表覆盖豆腐、土豆、豆类、米饭、面类、蛋、奶、酸奶、鸡、牛、猪、鸭、鱼、包子；已识别类别的查询必须有规范名或受控别名证据，做法字段、相似度和关系标签都不能凭空证明类别。规范名已经明确属于其他类别时，错误别名不能覆盖它。

嫩豆腐不能用土豆、黑豆或已标明的硬豆腐替代，炒饭必须有完整菜品证据，鸡翅不能用鸡胸肉替代。过滤发生在融合截取前三项之前，避免错误高分挤掉正确候选；精确命中和旧查询路径也使用同一规则。类别按食品名称识别，不把共有原料当成同类：土豆与土豆粉、米饭与米粉分别处理，`bean curd` 属于豆腐而不是普通豆类。

这组规则识别有限的身份特征，不是完整食物分类器。只有先证明确属豆腐，软硬未知时才沿用原有候选确认流程；没有类别证据时直接排除，全部被排除时返回 ASK 和空候选。规范名未知时可以使用受控别名，完全未知类别的查询仍走原检索流程。人工维护的做法变体关系允许更换做法，但不能覆盖基础类别、部位、豆腐类型或完整菜品约束。没有改变相似度阈值、候选数量或自动通过规则。

融合结果还要重读当前合格条目并再次核对身份，避免把旧候选当授权。结果动作固定 ASK，即便只剩一个相似候选也要确认。

**处理后变成什么，交给谁**

小林看到最多三个候选。选定的 ID 与版本交回图后，图核对它确实曾被提供，再权威重读，最后进入计算。

> 语法小注：`food := ...` 在表达式中取得并保存查询结果；后面的 is not None 排除已失格项。

## 5. 换一种输入，会走哪条路

| 情况 | 判断与处理 | 应观察的结果 |
|---|---|---|
| 唯一精确结果 | 精确通道直接返回 | 不调用向量模型 |
| Embedding 超时 | 按既定降级处理 | 仍可能返回文字候选 |
| 候选已撤销 | 重读资格排除 | 不能继续计算旧条目 |
| 名称相似但身份矛盾 | 融合前和回读后排除 | 不把硬豆腐、米饭原料、鸡胸肉冒充指定食物 |
| 嫩豆腐的高分邻居是土豆、黑豆 | 先检查基础类别 | 目录没有合适豆腐时为空候选，不凑满三项 |

## 6. 自己验证一次

在仓库根目录执行现有测试，使用后端已安装的测试环境：

```bash
cd backend
.venv/bin/python -m pytest tests/unit/test_hybrid_food_search.py tests/unit/test_food_search_identity.py -q
```

检查精确分支是否绕过模型、非精确是否始终 ASK，以及故障后候选集合；数据库相似度查询需另跑 integration/test_hybrid_food_search.py。

本轮运行范围与结果见[总目录验证记录](README.md)。替身测试证明指定输入下的代码行为，不能替代真实模型效果、数据库并发或页面验收。

2026-10-23 身份约束新增 34 项单测通过，完整后端 1163 项、冻结回归 63/63 通过；固定 24 项目录的真实检索由 27/30 变为 30/30。具体证据见[修复复验记录](../verification/2026-10-23-retrieval-identity-fix.json)。嫩豆腐仍会返回土豆、黑豆，说明有限身份规则不能替代完整基础类别约束；现有标签没有穷尽无关候选，不能从通过率推导 Precision 或全产品上线结论。

2026-10-24 已用 v2 规则修复上述跨类别候选：新增 69 项回归覆盖，完整后端 1232 项通过，冻结用例仍为 63/63。真实 PostgreSQL 测试让土豆、黑豆、米饭的相似度高于通用豆腐，验证类别过滤在前三项截断前发生；没有豆腐时返回空候选。同步纠正通道观测，区分“没有召回证据”和“召回后全部过滤”，不改冻结预期或判定表达式。本地修复阶段未调用付费模型，见[本地验证记录](../verification/2026-10-24-food-base-category.json)。

随后经用户批准，以同一源码完成[真实复验](../verification/2026-10-24-real-evaluation.json)：检索 30/30、文字 8/8；嫩豆腐在相同目录和查询向量下，从土豆/黑豆候选变为空候选 ASK，Langfuse 新旧 Run 的 Output 已核验。Recall@3/MRR@3 均保持 1.0，不是从本次修复得到提升；现有标签未穷尽所有无关候选，仍不计算 Precision。另有一个未用于业务查询的向量预取超时，费用未知，单独保留告警。

## 7. 读完应该能回答什么

1. 为什么精确优先？
2. 向量相近能证明什么、不能证明什么？
3. 确认后为什么还要查版本？

源码阅读顺序：[nutrition/service.py](../../backend/app/nutrition/service.py)。先跟本例函数走一遍，再展开旁支。

### 精确查询回归验证

`backend/tests/integration/test_hybrid_food_search.py` 使用真实 PostgreSQL 验证初始米饭条目可查询、取消资格后不可确认、同名发布来源必须追问且不调用向量模型。冻结检索评测会在可回滚事务内隔离所有既有目录，避免测试样本与初始化数据混合。测试通过只证明查询规则，不证明真实模型识别准确率。
