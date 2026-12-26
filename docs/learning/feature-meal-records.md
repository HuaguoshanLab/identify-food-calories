# 09 餐食确认与历史记录：把分析结果变成正式记录

[返回功能学习总目录](README.md)

用户确认保存后，后端从已完成的分析中取得报告，连同餐次、食用时间和营养快照写入正式餐食记录，供历史列表和统计使用。

## 从今日计划记一餐

在「计划」点某一餐的「我吃了」，核对克数和用餐时间，再点「确认记录」。取消不会写入。若实际只吃了一半，可输入计划克数的一半，记录页统计按实际量换算，计划卡仍展示原份量。点击「已记录」可查看详情或撤销。撤销会从统计中移除这一餐，随后可以重新确认。

1. [PlanMealRecordAction](../../frontend/src/features/plans/components/PlanMealRecordAction.tsx) 默认使用计划克数和设备当前时间。向 `POST /api/v1/meal-records/from-plan` 提交计划编号、版本、餐次、克数、时间、时区和幂等键。请求不含营养值。
2. [MealRecordService.confirm_plan_meal](../../backend/app/records/service.py) 锁定本人未删除的计划，从当前版本取出整餐，校验原份量与营养。按原始快照比例换算，保存为一个餐食项目。后续修改克数也按原始快照计算，避免累计舍入误差。保存和撤销都不会调用模型。
3. [PlanArchiveService.today](../../backend/app/planning/archive_service.py) 返回实际记录摘要。同一计划同一来源餐次跨版本最多有一条有效记录。换菜后可通过「已记录其他餐食」查看实际吃过的内容。删除计划不删除餐食记录，删除餐食记录也不改变计划。

验证时先取消再确认，刷新后检查「记录」的餐次、食物、时间、热量和营养。撤销后核对总量，再重新记录并生成下一版，确认旧记录仍在。浏览器用例见 [plans.spec.ts](../../frontend/tests/e2e/plans.spec.ts)，模拟模型用于稳定复现。后端集成用例另测并发重复提交、过期版本和跨账号访问。

## 1. 先看一个实际例子

小林看到「午餐 今天 12:30」。餐次和时间合适时，他可以直接点「确认并保存」。补录时点「调整」，选择餐次和用餐时间，再确认保存。连续点两次也只应记一餐。

这个例子贯穿下面的执行过程。示例数据用于理解代码，不是线上测量或真实模型效果证明。

## 2. 为什么需要这样实现

“分析一下这张照片”不一定意味着用户真的吃了这顿饭。未经确认就记入摄入会污染统计。保存时也不能相信浏览器随意提交的一组热量数字。

## 3. 一张图看懂全过程

```mermaid
flowchart TD
    N0["用户核对餐次和时间后确认保存"]
    N1["检查运行属于本人且已完成"]
    N0 --> N1
    N2["检查是否重复保存"]
    N1 --> N2
    N3["从后端完成报告生成快照"]
    N2 --> N3
    N4["记录营养、版本和本地日期"]
    N3 --> N4
    N5["历史列表与看板读取"]
    N4 --> N5
```

图展示主线，失败与追问分支在第 5 节对照阅读。

## 4. 跟着这个例子读代码

以下为当前源码的连续节选，省略外围处理，不能单独运行。每一步都说明调用位置和数据去向。

[MealSaveCard](../../frontend/src/features/agent/components/MealSaveCard.tsx) 默认展示餐次和本地用餐时间。展开或收起不会保存。时间无效时展开表单并提示更正，保存失败也保留原输入。

如果估算份量不合适，在「食物明细」点「调整食物」。[FoodCorrectionForm](../../frontend/src/features/agent/components/FoodCorrectionForm.tsx) 支持按项修改名称、做法和重量，也能排除食物或用文字调整重量。修改名称会重新估算该项，只改重量按原份量换算。编辑期间隐藏保存按钮，提交后要等新报告生成才能保存。保存成功后可从「查看记录」进入详情编辑。

### 4.1 先找到本人完成的运行并去重

**收到什么**

用户身份由后端认证。H5 提交会话编号、页面当前报告的版本（`analysis_revision`）、保存命令键、餐次和时间。旧客户端未提供版本时仍兼容原接口。

**代码在哪里**

[backend/app/records/service.py](../../backend/app/records/service.py) 的 `confirm_from_completed_run`。

```python
analysis = self._repository.lock_latest_analysis(thread_id=thread_id, user_id=user_id)
if analysis is None:
    raise MealRecordConfirmationUnavailable("completed report is unavailable")
revision, run = analysis
if analysis_revision is not None and analysis_revision != revision:
    raise MealRecordCommandConflict("analysis changed since review")
if run.status != "completed":
    raise MealRecordConfirmationUnavailable("completed report is unavailable")
by_command = self._repository.get_record_for_command_for_user(
    command_key=command_key, user_id=user_id, include_deleted=True
)
if by_command is not None and by_command.source_run_id != run.id:
    raise MealRecordCommandConflict("save idempotency key payload mismatch")
existing = by_command or self._repository.get_record_for_source_run_for_user(
    source_run_id=run.id, user_id=user_id, include_deleted=True
)
if existing is not None:
    if existing.deleted_at is not None:
        raise MealRecordCommandConflict("record was deleted")
    return existing
if self._repository.get_active_analysis_record(thread_id=thread_id, user_id=user_id) is not None:
    raise MealRecordCommandConflict("another version of this analysis was saved")
```

**为什么这样写**

保存和创建修正任务都会先锁定本人的分析会话。H5 上看到的是 100 克，如果另一个页面已把这份报告改成 150 克，旧页面的版本就对不上。此时接口返回 409，页面加载最新报告，等用户核对再保存。同一运行换一个命令键重试也会复用记录。若会话其他版本已有有效记录，拒绝再次记账。

**处理后变成什么，交给谁**

同一运行已有有效记录就直接返回。没有记录时，从最新已完成的运行读取报告。小林第二次点击不会因此增加一餐。

[AgentService.meal_report_with_record](../../backend/app/agent/service.py) 在读取时给原始报告附上当前记录编号。刷新后仍可点「查看记录 → 编辑」修改实际份量，原始估算保留。旧标签页尝试修正时会收到 409，页面重新读取保存状态。删除记录后，原报告显示已删除，旧保存请求不能恢复记录。

### 4.2 从后端报告生成正式快照

**收到什么**

拿到完成事件，报告来自后端，不是浏览器任意上传的一组热量。

**代码在哪里**

[backend/app/records/service.py](../../backend/app/records/service.py) 的 `confirm_from_completed_run`。

```python
event = self._repository.get_completed_report_for_run_for_user(
    run_id=run.id, user_id=user_id
)
if event is None:
    raise MealRecordConfirmationUnavailable("completed report is unavailable")
snapshot = self._validated_snapshot(
    event.payload.get("report"), original_servings=event.payload.get("original_servings")
)
```

**为什么这样写**

_validated_snapshot 检查能否保存。记录同时绑定来源运行、餐次、食用时间、时区和版本，以后能解释这份数值怎么算出来的。

**处理后变成什么，交给谁**

构建待保存的 `MealRecord`，填入当前营养总量与各食物项。若保存前改过克数，服务要用原始份量还原当前四项营养值，确认一致后才保存换算依据。以后调重时，`resize_estimate` 始终从原始份量开始算。旧版报告的重复做法由 [formatFoodName](../../frontend/src/features/records/api/foodName.ts) 在展示时处理，不改历史数据。

> 语法小注：`consumed_local_date` 是按用户提交时区换算后的日期，不是直接取服务器日期。

### 4.3 提交后才能作为历史记录

**收到什么**

记录对象和各子项已构建完，尚需数据库事务保存。

**代码在哪里**

[backend/app/records/service.py](../../backend/app/records/service.py) 的 `confirm_from_completed_run`。

```python
try:
    saved = self._repository.add_record(record)
    self._commit()
    return saved
except Exception:
    self._rollback()
    raise
```

**为什么这样写**

add_record 和 commit 成功才返回正式结果；失败回滚。否则界面可能显示保存成功却无法在历史找到。

**处理后变成什么，交给谁**

返回 saved，历史与看板按用户读取它。查看、修改和删除继续使用 get_record、update_record、delete_record 的归属检查。

> 语法小注：`except Exception` 不是忽略错误，回滚后还会 raise 交给上层。

## 5. 换一种输入，会走哪条路

| 情况 | 判断与处理 | 应观察的结果 |
|---|---|---|
| 运行未完成 | 拒绝确认 | 不创建记录 |
| 同运行重复保存 | 复用记录 | 不重复统计 |
| 保存前改到 1 克，保存后恢复原重 | 用首次校验的份量换算 | 四项营养值都恢复，不累计舍入误差 |
| 只改时间或另一项的重量 | 保留未调整项的营养值和估重标记 | 未经用户修正的重量仍显示为估算 |
| 另一页面已修正，旧页面保存 | 版本不匹配，返回 409 | 展示新报告，需重新确认 |
| 另一页面已删除记录，旧页面保存 | 拒绝恢复已删除的记录 | 显示已删除，隐藏保存入口 |
| 模型后续改变 | 旧记录仍用快照 | 历史数值不悄悄重算 |

## 6. 自己验证一次

在仓库根目录执行现有测试，使用后端已安装的测试环境：

```bash
cd backend
.venv/bin/python tests/run_pg.py --env-file .env.test.example -- .venv/bin/python -m pytest tests/records/test_record_service.py tests/integration/test_agent_vertical.py tests/integration/test_meal_records.py -q
```

[浏览器用例](../../frontend/tests/e2e/agent.spec.ts) 从米饭 100 克开始，覆盖三种提交顺序。

- 两个标签页各自点击保存，等两个请求都准备好后一起发往真实接口。两个命令键不同，返回的记录编号相同，看板只有 1 餐、130 千卡。
- 保存后刷新并从旧标签页提交修正，再到原记录改成 150 克。模拟模型下看板和历史应只有 1 餐、195 千卡。
- 先在第二个标签页修正，确认旧版本不能保存。删除记录后，在旧标签页重试也不能恢复这餐。

本轮运行范围与结果见[总目录验证记录](README.md)。替身测试证明指定输入下的代码行为，不能替代真实模型效果、数据库并发或页面验收。

## 7. 读完应该能回答什么

1. 为什么分析不自动等于吃过？
2. 命令键、运行和分析会话分别怎样防重？
3. 为什么保存目录版本和快照？

源码阅读顺序：[records/service.py](../../backend/app/records/service.py)。先跟本例函数走一遍，再展开旁支。
