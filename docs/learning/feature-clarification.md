# 07 追问与恢复：信息补齐后再计算

[返回功能学习总目录](README.md)

能根据常用份量估算时直接展示结果。缺少必要的份量、做法或可食部信息且无法合理估算时，Agent 暂停并保留进度。用户在同一对话补充后，只处理受影响项目；确定性工具拒绝结果时，安全终止。

## 核心能力

- 缺做法时，要求补充明确食物名称，再根据做法和食用量估算。
- 含骨头等不可食部分时，要求实际食用的可食部克数，不自动推算去骨比例。
- 同一道菜缺多个字段时逐项追问，尚未回答的字段保留；答案非法时继续等待。
- 工具返回 `BLOCK` 时进入 `failed/stop`，清除报告；不会把数值校验失败误报为缺重量。

## 业务背景

“鸡肉180g”未说明做法，营养值可能不同；“带骨鸡腿180g”也不能把整重当食用重量。先追问这些信息。模型明确无法估算时披露为未计入项。

模型根据补全的食物名称和克数返回整份估算，后端检查营养值并汇总。

## 整体执行流程

```mermaid
flowchart TD
    A[模型观察与缺失字段] --> B{信息是否充分}
    B -->|否| C[生成问题并 interrupt 保存检查点]
    C --> D[同一对话收到公开 input 请求]
    D --> E[校验答案归属、名称长度和重量]
    E -->|非法| C
    E -->|有效| B
    B -->|是| F[批量估算整份营养与校验]
    F -->|ASK| C
    F -->|BLOCK 或非可用校验结果| G[failed / stop，清除旧报告]
    F -->|PASS 或 WARN| H[报告与来源、披露未计入项]
```

PostgreSQL 业务账本保存用户归属、运行和事件；LangGraph PostgreSQL Checkpointer 保存短期图状态。浏览器通过实际 API 与 SSE 获取结果，不能直接修改检查点。

## 关键代码

- [graph.py](../../backend/app/agent/graph.py)：`_meal_parse_node` 保存缺失字段；`_resolve` 在估算前生成做法/可食部问题；`_apply_resume` 原子校验答案，只移除已经回答的字段。`_meal_interrupt_node` 调用原生 `interrupt()`，`ainvoke` 使用 `Command(resume=...)` 恢复。
- [service.py](../../backend/app/agent/service.py)：`resume_payload_for_text` 将公开文本转为答案；克数和可食部统一走 `parse_weight_grams`，做法转为明确名称。Service 在执行前校验用户对线程的所有权。
- [weight.py](../../backend/app/agent/weight.py)：统一重量换算与范围校验。`is_household_portion` 只识别“半碗”“两个”等补充表达，具体重量由模型估算。已知带骨总重时仍需明确可食重量。
- [AnalyzePage.tsx](../../frontend/src/features/agent/components/AnalyzePage.tsx) 通过同一接口提交份量、做法、可食部重量和候选选择。提交成功后，后台可能还没开始处理答案。如果仍读到等待状态，`applySnapshot` 最多再读取四次，然后重新连接进度流，避免旧问题让页面提前停止等待。这个过程不会重新提交答案。

以下只展示答案形状，省略外围校验，不能单独执行：

```python
# 用户补充具体做法对应的名称，后端随后请求整份估算。
{"answers": {"chicken": {"name": "鸡胸肉"}}}
# 用户提供实际食用重量；公开接口也接受 "0.12kg" 并统一换算。
{"answers": {"chicken": {"grams": "120"}}}
```

恢复时增加项目输入版本，标记 `is_dirty`（需要重算）。未受影响且已有有效计算的项目保留。修正后遇到 BLOCK 时，上一份成功报告也必须清除。

## 难懂语法

- `tuple`：不可变序列，适合保存有界状态；更新时生成新序列。
- `model_copy(update=...)`：生成新的 Pydantic 状态；它本身不替代输入校验，名称和重量要先校验。
- `interrupt()` / `Command(resume=...)`：前者持久化暂停，后者让真实图继续执行。新建 Graph 对象后仍可从相同线程的检查点恢复。
- `continue`：跳过当前食物的后续估算和校验，其他食物仍可处理。

## 验证方法

```bash
cd backend
.venv/bin/python -m pytest tests/unit/test_meal_clarification_failures.py \
  tests/unit/test_runtime_foundation.py tests/unit/test_weight_input.py -q
.venv/bin/python tests/run_pg.py --env-file .env.test.example -- \
  .venv/bin/python -m evals.run run --report /tmp/agent-clarification-fixed.json
```

回归测试覆盖原问题、补充恢复、多字段顺序、非法答案后重试、BLOCK 和清除旧报告；新评测见[整份估算回归](../../backend/evals/README.md)。运行结果和浏览器范围见 [本次验证记录](../verification/2026-10-22-meal-clarification-fix.md)。Fake 测试和合成浏览器观察不证明真实模型理解准确率。

常见错误：仅生成问题而不实现答案恢复；补完一个字段就删除其他缺失字段；把 BLOCK 转成克数追问；失败后仍向用户展示上一份成功报告。
