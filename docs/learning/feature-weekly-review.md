# 每周饮食复盘

[返回功能学习总目录](README.md)

复盘先统计已确认记录，再让文字模型根据允许的事实提出建议。用户看到的天数、餐数和营养总量由后端汇总，模型只能补充文字。

## 为什么记录少时不生成建议

假设一周只记录了两天。空白日期可能是漏记，不能推断那几天没有进食。[WeeklyReviewService.get_public_weekly_review](../../backend/app/dashboard/service.py)要求至少覆盖 4 天且有 8 餐，任一条件不足即返回统计和 `insufficient_coverage`，不会为生成建议请求模型。

## 从一周记录到页面

```text
统计时区与周起点 → 汇总有效记录 → 检查覆盖天数和餐数
  → 检查后台运行策略 → 查询同用户、同周、同事实与版本的缓存
  → 未命中时先提交生成中状态 → 运行周复盘图 → 校验建议 → 提交结果并返回
```

1. [公开接口](../../backend/app/dashboard/api.py)从登录身份取得用户。`_review_window` 按用户统计时区确定本地日期。省略 `week_start` 时取本周一，显式指定时须为已结束周的周一。
2. [看板服务](../../backend/app/dashboard/service.py)中的 `_facts` 汇总每日记录。下面是服务中的关键分支，省略响应构造与后续缓存逻辑。

```python
if facts.coverage_days < 4 or facts.meal_count < 8:
    return response("insufficient_coverage")
```

3. 缓存键包含用户、周起点、事实摘要、图、提示词、结构和运行配置版本。事实摘要区分本周和已结束周。图、提示词与结构版本取自实际运行的复盘图。模型模式和后台策略版本也进入缓存键。同一键下，查询与刷新共用一个结果。
4. [WeeklyReviewGraph](../../backend/app/dashboard/weekly_review_graph.py)使用非持久化 StateGraph。`_provider_node` 检查剩余时间与调用预算，`_semantic_validation_node` 检查免责声明、建议类别和文字。只有规定的结构或安全校验失败可以进入有限重试，结果未知时不盲目重发。
5. 服务将一至三条合格建议映射为 `success`。暂时不可用可返回 `retryable_error`，不宜展示建议时返回 `safety_abstain`。接口不回传原始模型错误。

## 后台调整模型策略

达到覆盖条件后，[接口装配](../../backend/app/dashboard/api.py)调用现有的 [admit_runtime_call](../../backend/app/admin/service_runtime.py)。未配置、禁用、旧型号或预算为零时只返回统计，不创建生成记录。重新启用后，新的策略版本独立缓存。旧记录不会被改写。

[WeeklyReviewRuntime.from_policy](../../backend/app/dashboard/weekly_review.py) 把同一份非密钥快照交给模型工厂。单次复盘的累计费用检查取图原有上限、后台单次上限和周期上限中的最小值。该检查使用服务商返回的费用，无法撤销已产生的费用，也不统计其他运行的周期累计支出。

## 多次打开记录页时的处理

[claim_weekly_review](../../backend/app/dashboard/repository.py) 按完整缓存键取得 PostgreSQL 事务锁，首次写入 `running` 后由服务提交。等模型时不占着锁。并发请求读取同一行，短时间内可重新查询。一分钟后仍未完成就只展示统计，避免在进程中断后凭时间推断模型没有计费。

- 成功后，`finalize_weekly_review` 只允许更新本人的生成中记录。再次读取时核验建议文本的摘要。摘要不符时不展示或重发。
- 服务商明确返回暂时性失败时，普通查询只返回 `retryable_error`。用户主动刷新才可再次取得生成权。
- 超时、结果未知或调用抛出异常时，保留 `outcome_unknown`。安全校验未通过时保留拒绝状态。两者都只展示统计。若生成后写库失败，已提交的占位仍能阻止重复请求。

## 关键语法

- `asyncio.timeout(remaining)` 限制当前等待的剩余时间，避免每次重试重新获得完整预算。
- `set(categories) <= set(facts.allowed_patterns)` 检查建议类别是否都在允许范围内。另行比较列表和集合长度，防止重复类别。`validate_weekly_review_semantics` 还会拒绝含数字或禁用措辞的建议。

## 验证方法

在 `backend/` 执行以下命令，观察低覆盖时的模型调用次数、缓存命中、超时与不安全输出的处置。

```bash
uv run pytest -q tests/dashboard/test_weekly_review_graph.py tests/dashboard/test_weekly_review_cache_service.py tests/unit/test_weekly_review_api.py
```

[缓存集成测试](../../backend/tests/integration/test_weekly_review_cache_repository.py)和[公开接口测试](../../backend/tests/integration/test_weekly_review_public_api.py)需要[隔离数据库](../../backend/README.md#测试与质量检查)。后者通过注册、登录、分析和确认保存写入四天八餐，在模型替身等待时并发刷新，再次读取和刷新，检查跨请求只生成一次。它还通过后台接口禁用和重新启用模型，检查旧版本的缓存不会跨版本复用。[记录页面用例](../../frontend/tests/e2e/records-weekly-review.spec.ts)检查浏览器上的低覆盖提示。替身测试无法证明真实模型建议质量。
