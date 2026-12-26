# 验收与评测证据

这里保留各次运行的输入范围、操作、结果、失败和未覆盖项。日期对应当时的代码和环境。请先查[当前产品边界](../product.md)与[现行评测方法](../../backend/evals/README.md)，再判断历史结论是否适用。

## 图片估算与追问

以下记录均来自 2026-12-26。多份报告复用了同一批图片，不能把各轮样本数相加当成独立样本，也不能把固定输出回放等同于再次调用模型。

| 记录 | 适合回答的问题 |
|---|---|
| [图片识别、估重与追问](2026-12-26-vision-estimates.md) | 真实请求、规则回放、页面核对与保存分别覆盖哪些环节 |
| [免补答同图复测](2026-12-26-unaided-estimates.md) | 未经用户修正的首轮结果与换算复核有何差异 |
| [新图与大误差](2026-12-26-new-photos.md) | 更换样本后有哪些失败和标注争议 |
| [同图配对比较](2026-12-26-paired-photos.md) | 全部上传、直接完成和共同完成三种口径有何区别 |
| [堆叠与低估](2026-12-26-stacked-photos.md) | 固定堆叠子集的份量、热量、追问及大误差如何变化 |

## 历史功能与运行记录

| 日期 | 证据 | 阅读边界 |
|---|---|---|
| 09-04 至 09-06 | [看板与后台](2026-09-04-dashboard-admin-browser.md) · [H5 旧版基线](2026-09-06-h5-restyle-baseline.md) · [界面变更记录](../ui/README.md) | 旧界面和当时的认证流程 |
| 09-12 至 09-15 | [指定菜谱](2026-09-12-recipe-selection.md) · [规划与后台](2026-09-15-planning-optimization.md) | 旧候选库与目录管理已下线，不据此验收当前餐单 |
| 09-20 至 09-28 | [StateGraph 迁移](2026-09-20-stategraph-migration.md) · [运行可靠性](2026-09-28-runtime-optimization.md) | 图、线程、就绪和错误恢复的当时验证 |
| 10-21 | [输入追踪生命周期](2026-10-21-input-trace-lifecycle.md) · [Langfuse 覆盖](2026-10-21-langfuse-coverage.md) · [清理批次](2026-10-21-retention-tracing-batch.md) | 历史检索链路不再是现行调用顺序 |
| 10-22 | [追问与工具拒绝](2026-10-22-meal-clarification-fix.md) · [视觉追踪载荷](2026-10-22-vision-trace-payloads.md) | 保留当时的失败模式和隐私边界 |

## 旧版模型与检索评测

- 10-22 的[标签复核](2026-10-22-real-model-label-review.json)与[采集前检查](2026-10-22-real-model-preflight.json)。
- 10-23 的[审核清单](2026-10-23-evaluation-review-manifest.json)、[评测结果](2026-10-23-real-evaluation.json)与[身份匹配修复](2026-10-23-retrieval-identity-fix.json)。
- 10-24 的[基础类别](2026-10-24-food-base-category.json)、[审核凭据](2026-10-24-real-evaluation-approval.json)与[复评结果](2026-10-24-real-evaluation.json)。

旧标签、报告与审批记录保持原样。现行分析按名称、实际份量和整份营养核验。旧检索分数不能用于当前模型的准确度或发布声明。

新增需长期引用的证据时，使用首次验收日期和主题命名，分开写明真实页面、公开 API、自动化和未验证范围。只记录角色和必要的非敏感结果，省略账号、密钥、验证码、令牌、用户原文和图片。
