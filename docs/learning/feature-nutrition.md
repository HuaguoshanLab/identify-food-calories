# 06 整份营养估算与校验

示例值为 250 克菜品 357.8 千卡，蛋白质 24 克、脂肪 10 克、碳水 43 克。即使没有标准菜名也可得到结果，后端只能阻止明显异常，无法核实实际用油量。

## 请求经过哪些步骤

```text
整份估算 → 校验范围和一致性 → 汇总 → 确认后保存报告与换算依据
            ↑                    ↓
       改名称或做法时重新估算    只改重量时从原份量换算并再次校验
```

## 跟着代码走

1. [ServingDTO](../../backend/app/providers/reasoning/dto.py) 要求四个字段齐全。能量单位为千卡，其他三项为克。
2. [validate_serving](../../backend/app/nutrition/estimates.py) 拒绝非有限值、负数、超重、营养质量和能量矛盾。通过时保留模型整份值，规范到一位小数，公式仅做检查。
3. [图中的 _apply_correction 和 _resolve](../../backend/app/agent/graph.py) 在第一次改重时留下原始克数和四项已校验值。改为 125 克时，`resize_estimate` 计算 357.8 × 125 ÷ 250，得到 178.9 千卡。三项营养素也各自换算一次。改到 3 克再改回 250 克，仍从 250 克原值计算。
4. [AgentService._finish_run](../../backend/app/agent/service.py) 把换算依据按食物项编号存在完成事件中，与公开报告分开。浏览器只能提交食物、做法、重量或排除操作。
5. [confirm_from_completed_run](../../backend/app/records/service.py) 在用户确认后读取事件。存在原始份量时，`_validated_snapshot` 必须能按当前克数逐项还原报告的四个值，才将依据写入餐食的 `original_serving`。此后修改仍从最初的 250 克算起。

## 换一种输入

| 操作 | 处理 | 额外模型请求 |
|---|---|---|
| 照片估重有可选提示 | 直接查看报告，按需调整，仍须用户主动保存 | 0 |
| 照片估重待核对，选择保留 | 沿用已经校验的克数和营养，继续标记估重 | 0 |
| 只修正已校验项目的克数 | 从原始份量换算并校验，清除估重标记 | 0 |
| 保存前改成另一种食物，或把鸡胸肉改成煎鸡胸肉 | 放弃该项旧依据，按当前重量重新估算。其他未改项目保留 | 需要补估，多个改名项合并请求 |
| 只补充之前缺失的份量 | 原先没有可用的整份估算，按新信息估算 | 需要补估 |
| 原始快照无效、与报告不符 | 停止换算或拒绝保存，避免把错误数值计入看板 | 0 |

照片中的件数只帮助估重。营养模型返回的是所有件数合计的整份值，不能再乘一次件数。画面估重与按件估重合并时，`_resolve` 先留下按件合计的已校验值。例如两种估重为 81 克和 100 克，采用几何平均 90 克。此时显示的营养按 100 克原份量换算到 90 克。`_change_weight` 仍从同一份 100 克原值换算，不从 90 克结果再次缩放。

再看一个来自[模拟测试](../../backend/tests/unit/test_agent_multimodal.py)的体积示例。视觉模型估计一份时蔬 144 克、125 毫升。营养模型按 144 克给出整份营养，另估计同样的菜装满 250 毫升约为 200 克。[\_check_measure](../../backend/app/nutrition/estimates.py) 算得参考重量为 125 × 200 ÷ 250 = 100 克。两项置信度、重量和热量差都通过检查时，取 144 与 100 的几何平均 120 克。报告按 144 克原值换算，不能把 200 克当成本餐食用量。

假如还能看出这份时蔬占地约 50 平方厘米，平均厚度约 25 毫米，相乘后除以 10，得到 125 毫升。它和松装体积一致，校对后仍是 120 克。两种估计来自同一张照片，合并使用一次。如果两种体积明显冲突，保留画面重量并提示核对。成堆的小颗粒仍按总件数估算。只有参考重量和画面重量指向同一方向，且满足[重量校对规则](../../backend/app/nutrition/README.md)时，才微调高热量小颗粒的按件估重。

堆叠和密度冲突有两种不同的处理。若上层挡住下层，`assess_visual_portion` 可以阻止体积换算继续降低估重。即使两种体积相近，它们还会共用同一个参考杯重。对于名称、形态符合条件的炒蛋或熟鸡胸肉丁，若杯重与[同种食物的密度参考](../../backend/app/nutrition/household.py)严重冲突，而且后者按相同体积换算足以支持原重，则保留画面克数并提示核对。参考密度不会填补缺失的重量或营养数字。

若模型在核对体积时给出的整份重量和请求克数相差超过 0.1 克，后端无法判断营养值对应哪一份，停止生成报告。仅杯重缺失或超出采用范围时不使用它。已经触发的高影响核对不会因为换算后热量降低而取消。实际命中率见[新图实测](../verification/2026-12-26-new-photos.md)和[同图堆叠复测](../verification/2026-12-26-stacked-photos.md)。

[estimate_foods](../../backend/app/providers/reasoning/deepseek.py) 的提示词要求按实际个数换算，最后再舍入。计量示例来自 [Mayo Clinic 的常用份量表](https://www.mayoclinic.org/healthy-lifestyle/nutrition-and-healthy-eating/in-depth/high-fiber-foods/art-20050948)。28.35 克约为 23 粒杏仁或 49 粒开心果仁。个体大小和遮挡都会造成误差。示例只帮助理解单位，营养值仍由模型按本餐份量估算、由工具校验。模型还需区分生熟、轻薄裹酱与大量酱料。

较小的水果尤其容易混淆单颗和整份重量。提示词参考[加拿大卫生部常用份量](https://aliments-nutrition.canada.ca/cnf-fce/serving-portion?id=1705&lang=fre)中约 50 颗鲜蓝莓合计 68 克的例子。实际数量和大小仍以本次识别为准。

举一个模拟例子。照片中有 42 粒完整榛仁，画面估计 45 克，模型按件估计 42 克、252 千卡。[常用计量](../../backend/app/nutrition/household.py)给出的参考约为 56.7 克。两种线索都在[校对范围](../../backend/app/nutrition/README.md)内时，`_check_kernel_mass` 取 42 和 56.7 的几何平均，约 48.8 克。工具按原始 42 克的整份营养换算，得到 292.8 千卡。用户手动改为 21 克时仍从 42 克换算，得到 126 千卡。混合果仁、糖衣或碎粒没有此项换算。缺少营养结果仍需补充。

实际烹调方式和油量仍会影响结果。历史记录没有原始份量时，保留已有重量和营养作为首次编辑依据。没有新增数据库字段。回退时保留餐食数据，先结束或重新发起带新字段的未保存分析，再回退服务版本，避免旧程序读取新检查点失败。

## 本地复现

从 backend 目录执行，先启动 postgres-test 和 mailpit。

```bash
uv run python tests/run_pg.py --env-file .env.test.example -- uv run pytest -q tests/unit/test_nutrition.py tests/unit/test_visual_measures.py tests/unit/test_agent_multimodal.py tests/unit/test_text_servings.py tests/integration/test_agent_vertical.py tests/records/test_record_service.py
```

## 理解检查

为什么不按每百克再乘一次？哪些结果会被挡住？重复编辑如何避免舍入累积？

按上文函数出现的顺序阅读。测试使用隔离 PostgreSQL 与模拟模型，只验证业务流程和约束，不能证明真实模型精度。
