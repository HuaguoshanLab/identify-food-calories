# 追问与恢复：信息补齐后再计算

[返回功能学习总目录](README.md)

能根据常用份量估算时直接展示结果。缺少必要的份量、做法或可食部信息且无法合理估算时，Agent 暂停并保留进度。用户在同一对话补充后，只处理受影响项目；确定性工具拒绝结果时，安全终止。

## 核心能力

- 缺做法时，要求补充明确食物名称，再根据做法和食用量估算。
- 含骨头等不可食部分时，要求实际食用的可食部克数，不自动推算去骨比例。
- 照片中无法确认食物时，允许一次补齐名称、做法与克数。只补名称时再问重量。答案非法时继续等待。
- 已有数值且通过校验的照片项目可以请求核对。用户可以保留估算、改重量，或在做法问题中同时改名称和重量。保留不会去掉估重标识。缺少必要信息的项目不能直接保留。
- 若只需要提醒，`_build_report` 会给对应估重项附上 `check_portion: true`。没有其他问题时会话直接完成。H5 在该食物下方提示“建议核对份量”，允许直接查看报告或点“调整食物”。页面没有自动提交答案，保存仍须单独确认。改成用户填写的克数后提示消失。
- [照片份量校对](feature-image-analysis.md)出现较大分歧时可以保留画面估重并提示。换算前后都要检查高影响项目，模型明确要求确认的问题继续保留。补答或编辑时，`_CLEAR_VISUAL_MEASURES` 清除该项原有的件数、体积、面积厚度折算量、片重、堆叠标记和切段参考重量，避免再次调整用户填写的克数。
- `_equivalent_preparation` 可以分开处理切法与做法。例如 `boiled or poached, cubed` 是同类水煮做法加切块，不必单为切块再问。如果备选做法跨类、还提到用油或酱料，或模型明确要求确认，继续核对。
- [模拟测试](../../backend/tests/unit/test_agent_multimodal.py)中，150 克主食上有 4 颗小果，画面估计 10 克，按件估计 2 克。两种份量都通过校验，相差 8 克、4 千卡。[small_meal_impact](../../backend/app/nutrition/estimates.py) 将所有此类分歧的绝对差相加，确认对整餐的重量和热量影响都很小时才改为提示。只有小果、主食本身待核对，或另有一份相同分歧导致累计差异过大时，仍然追问。
- 工具返回 `BLOCK` 时进入 `failed/stop`，清除报告；不会把数值校验失败误报为缺重量。

## 业务背景

“鸡肉180g”没有明确做法，能按常见做法合理估计时可直接给出结果。如果“带骨鸡腿180g”缺少可食部线索且无法估算，就需要先问实际吃了多少。模型明确无法估算某项营养时披露为未计入项。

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
- [AnalyzePage.tsx](../../frontend/src/features/agent/components/AnalyzePage.tsx) 通过同一接口提交份量、做法、可食部重量和名称确认。提交成功后，后台可能还没开始处理答案。如果仍读到等待状态，`applySnapshot` 最多再读取四次，然后重新连接进度流，避免旧问题让页面提前停止等待。这个过程不会重新提交答案。

[ClarificationCard](../../frontend/src/features/agent/components/ClarificationCard.tsx) 按题目能力显示输入框与保留按钮。用户需要逐项选择，页面不会代为接受。[服务层](../../backend/app/agent/service.py)解析补答文本中的 JSON。下面三个示例各自独立，省略外围请求字段。食物编号应取自当前问题。

**补充做法对应的名称**，后端随后请求整份估算。

```json
{"answers": {"chicken": {"name": "鸡胸肉"}}}
```

**提交实际食用重量**，也可输入 `0.12kg`，后端统一换算为克。

```json
{"answers": {"chicken": {"grams": "120"}}}
```

**保留一项估重，同时补齐另一项的名称和克数**，需对应问题允许这两种操作。

```json
{"answers": {"side": {"accept_estimate": true}, "main": {"name": "清蒸鱼", "grams": "160"}}}
```

`_meal_interrupt_node` 从恢复时重新计时，保留之前已经消耗的执行时间。等待用户回答不会耗尽 45 秒的执行预算。修改项增加输入版本并标为需要重算。保留估算和未受影响的项目复用校验结果，不再次调用模型。修正后遇到 BLOCK 时清除旧报告。

已有完整估算时，「调整食物」提交 `corrections`。服务先核对目标和允许修改的字段，空白名称、错误的项目编号或夹带热量的修改会在创建新运行前被拒绝。只改重量时，`_apply_correction` 固定原始份量，`_resolve` 直接换算。改名或做法时清除原始份量，按当前重量重新估算该项。已经保存的餐食从记录详情编辑。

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

回归测试覆盖原问题、补充恢复、多字段顺序、非法答案后重试、BLOCK 和清除旧报告；新评测见[整份估算回归](../../backend/evals/README.md)。当时的运行结果和浏览器验证范围见 [2026-10-22 验收记录](../verification/2026-10-22-meal-clarification-fix.md)。Fake 测试和合成浏览器观察不证明真实模型理解准确率。

常见错误：仅生成问题而不实现答案恢复；补完一个字段就删除其他缺失字段；把 BLOCK 转成克数追问；失败后仍向用户展示上一份成功报告。
