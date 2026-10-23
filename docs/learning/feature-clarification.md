# 07 追问与恢复：信息补齐后再计算

[返回功能学习总目录](README.md)

餐食缺重量、做法或可食部信息时，Agent 暂停并保留进度。用户在同一对话补充后，只处理受影响项目；确定性工具拒绝结果时，安全终止。

## 核心能力

- 缺做法时，要求补充明确食物名称，再重新检索目录。用户只回复“熟”不能授权系统猜一种菜。
- 含骨头等不可食部分时，要求实际食用的可食部克数，不自动推算去骨比例。
- 同一道菜缺多个字段时逐项追问，尚未回答的字段保留；答案非法时继续等待。
- 工具返回 `BLOCK` 时进入 `failed/stop`，清除报告；不会把目录或数值校验失败误报为缺重量。

## 业务背景

“鸡肉180g”未说明做法，营养值可能不同；“带骨鸡腿180g”也不能把整重当食用重量。这些是需要澄清的信息，不能直接当成目录外食物完成一份部分报告。真正目录外且信息完整的食物仍按原合同披露为未计入项。

模型负责给出食物观察和缺失字段，目录工具决定可计算身份，营养工具负责数值。追问不会把模型变成营养计算器。

## 整体执行流程

```mermaid
flowchart TD
    A[模型观察与缺失字段] --> B{信息是否充分}
    B -->|否| C[生成问题并 interrupt 保存检查点]
    C --> D[同一对话收到公开 input 请求]
    D --> E[校验答案归属、名称长度和重量]
    E -->|非法| C
    E -->|有效| B
    B -->|是| F[重查目录、确定性计算与校验]
    F -->|ASK| C
    F -->|BLOCK 或非可用校验结果| G[failed / stop，清除旧报告]
    F -->|PASS 或 WARN| H[报告与来源、披露未计入项]
```

PostgreSQL 业务账本保存用户归属、运行和事件；LangGraph PostgreSQL Checkpointer 保存短期图状态。浏览器通过实际 API 与 SSE 获取结果，不能直接修改检查点。

## 关键代码

- [graph.py](../../backend/app/agent/graph.py)：`_meal_parse_node` 保存缺失字段；`_resolve` 在检索前生成做法/可食部问题；`_apply_resume` 原子校验答案，只移除已经回答的字段。`_meal_interrupt_node` 调用原生 `interrupt()`，`ainvoke` 使用 `Command(resume=...)` 恢复。
- [service.py](../../backend/app/agent/service.py)：`resume_payload_for_text` 将公开文本转为答案；克数和可食部统一走 `parse_weight_grams`，做法转为明确名称。Service 在执行前校验用户对线程的所有权。
- [weight.py](../../backend/app/agent/weight.py)：统一单位换算与范围校验，不推断食物份量或营养。
- [AnalyzePage.tsx](../../frontend/src/features/agent/components/AnalyzePage.tsx)：做法名称输入、可食部重量输入和候选选择，都通过同一公开补充接口提交。

以下只展示答案形状，省略外围校验，不能单独执行：

```python
# 用户补充具体做法对应的名称，后端随后重新检索目录。
{"answers": {"chicken": {"name": "鸡胸肉"}}}
# 用户提供实际食用重量；公开接口也接受 "0.12kg" 并统一换算。
{"answers": {"chicken": {"grams": "120"}}}
```

恢复时增加项目输入版本，标记 `is_dirty`（需要重算）。未受影响且已有有效计算的项目保留。修正后遇到 BLOCK 时，上一份成功报告也必须清除。

## 难懂语法

- `tuple`：不可变序列，适合保存有界状态；更新时生成新序列。
- `model_copy(update=...)`：生成新的 Pydantic 状态；它本身不替代输入校验，名称和重量要先校验。
- `interrupt()` / `Command(resume=...)`：前者持久化暂停，后者让真实图继续执行。新建 Graph 对象后仍可从相同线程的检查点恢复。
- `continue`：跳过当前食物的后续检索/计算，其他食物仍可处理。

## 验证方法

```bash
cd backend
.venv/bin/python -m pytest tests/unit/test_meal_clarification_failures.py \
  tests/unit/test_runtime_foundation.py tests/unit/test_weight_input.py -q
.venv/bin/python tests/run_pg.py --env-file .env.test.example -- \
  .venv/bin/python -m evals.run run --report /tmp/agent-clarification-fixed.json
```

回归测试覆盖原问题、补充恢复、多字段顺序、非法答案后重试、BLOCK 和清除旧报告；固定评测的输入、预期和判定标准保持不变。运行结果和浏览器范围见 [本次验证记录](../verification/2026-10-22-meal-clarification-fix.md)。Fake 测试和合成浏览器观察不证明真实模型理解准确率。

常见错误：仅生成问题而不实现答案恢复；补完一个字段就删除其他缺失字段；把 BLOCK 转成克数追问；失败后仍向用户展示上一份成功报告。
