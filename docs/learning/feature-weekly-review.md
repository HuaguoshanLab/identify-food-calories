# 每周饮食复盘

[返回功能学习总目录](README.md)

复盘先统计已确认记录，再让文字模型根据允许的事实提出建议。用户看到的天数、餐数和营养总量由后端汇总，模型只能补充文字。

## 为什么记录少时不生成建议

假设一周只记录了两天。空白日期可能是漏记，不能推断那几天没有进食。[WeeklyReviewService.get_public_weekly_review](../../backend/app/dashboard/service.py)要求至少覆盖 4 天且有 8 餐，任一条件不足即返回统计和 `insufficient_coverage`，不会为生成建议请求模型。

## 从一周记录到页面

```text
统计时区与周起点 → 汇总有效记录 → 检查覆盖天数和餐数
  → 查询同用户、同周、同事实与版本的缓存
  → 未命中时运行周复盘图 → 校验建议 → 缓存合格结果并返回
```

1. [公开接口](../../backend/app/dashboard/api.py)从登录身份取得用户。`_review_window` 按用户统计时区确定本地日期。省略 `week_start` 时取本周一，显式指定时须为已结束周的周一。
2. [看板服务](../../backend/app/dashboard/service.py)中的 `_facts` 汇总每日记录。下面是服务中的关键分支，省略响应构造与后续缓存逻辑。

```python
if facts.coverage_days < 4 or facts.meal_count < 8:
    return response("insufficient_coverage")
```

3. 缓存键包含用户、周起点、事实摘要、图、提示词、结构和运行配置版本。刷新仍走同一套覆盖与缓存规则。事实或版本变化时重新判断。
4. [WeeklyReviewGraph](../../backend/app/dashboard/weekly_review_graph.py)使用非持久化 StateGraph。`_provider_node` 检查剩余时间与调用预算，`_semantic_validation_node` 检查免责声明、建议类别和文字。只有规定的结构或安全校验失败可以进入有限重试，结果未知时不盲目重发。
5. 服务将一至三条合格建议映射为 `success`。暂时不可用可返回 `retryable_error`，不宜展示建议时返回 `safety_abstain`。接口不回传原始模型错误。

## 关键语法

- `asyncio.timeout(remaining)` 限制当前等待的剩余时间，避免每次重试重新获得完整预算。
- `set(categories) <= set(facts.allowed_patterns)` 检查建议类别是否都在允许范围内。另行比较列表和集合长度，防止重复类别。`validate_weekly_review_semantics` 还会拒绝含数字或禁用措辞的建议。

## 验证方法

在 `backend/` 执行以下命令，观察低覆盖时的模型调用次数、缓存命中、超时与不安全输出的处置。

```bash
uv run pytest -q tests/dashboard/test_weekly_review_graph.py tests/dashboard/test_weekly_review_cache_service.py tests/unit/test_weekly_review_api.py
```

[缓存集成测试](../../backend/tests/integration/test_weekly_review_cache_repository.py)需要[隔离数据库](../../backend/README.md#测试与质量检查)。[记录页面用例](../../frontend/tests/e2e/records-weekly-review.spec.ts)检查浏览器上的低覆盖提示。替身测试无法证明真实模型建议质量。
