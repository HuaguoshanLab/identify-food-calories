# 图片识别安全输入输出验收（2026-10-22）

## 实现范围

原来的视觉 Observation 只记录计量，所以 Input/Output 显示 `null`。用户明确要求增加安全输入摘要和清洗后的食物名、估算克数与置信度。

- `backend/app/providers/vision/tracing.py` 定义显式投影。Input 仅含 `mime_type`、`width`、`height`、`byte_size`、`prompt_version`、`schema_version`；Output 每项仅含 `food_name`、`estimated_grams`、`confidence`，最多 20 项。
- `core/tracing.py::traced` 默认仍不记录载荷，只在调用方提供投影时写入摘要；核心层不导入视觉 DTO。Qwen 与 Fake 复用同一投影。
- 不复制原图、Base64、图片 locator/URL/摘要哈希、请求/项目 ID、完整提示词、厂商响应、烹饪描述和份量线索。食物名按原清洗器处理邮箱、手机号、Bearer，遇到 URL、文件路径、图片文件名、长编码串或疑似密钥则隐藏该名称；版本字段只接受约定的版本格式。
- 未知克数保留 `null`，不编造估重。调用前写 Input，结果通过 Provider DTO 校验后才写 Output；调用或结构校验失败时不构造成功输出。投影和导出故障不改变业务返回、原异常和计量。Phoenix 仍不导出业务载荷。

本轮不改识别提示词、模型选择、营养计算、状态机、数据库或前端产品代码。回滚恢复本轮追踪投影和接入代码即可，不涉及迁移。旧 Observation 的 `null` 不回填。

## 自动测试

修复前，新增测试中 15 项因缺少安全 Input/Output 失败，Phoenix 无载荷保护 1 项通过。最终新增文件为 22 项，覆盖真实 Qwen HTTP Mock 与 Fake 的相同投影、业务结果不被脱敏过程修改、邮箱/手机/Bearer 清洗、URL/文件/图片引用/编码串/密钥隐藏、未知份量、未知版本、错误响应、超时、导出故障、投影故障及 Phoenix 隔离。

原 `test_model_metrics_never_export_images_vectors_or_treat_cny_as_usd` 禁止整条记录出现食物名的断言，与本次授权的新 Output 合同冲突。替换为：视觉不含图片引用或摘要哈希；Embedding 仍无文本/向量或 Input/Output；CNY/USD 断言保持。新测试另外精确断言视觉输入六字段、输出三字段，并验证原业务 DTO 未被修改，没有通过放宽图像安全断言使测试通过。

最终结果：

- 后端定向测试 **525 项通过**（4.42 秒），含两项既有 Starlette 422 弃用警告。
- PostgreSQL 集成测试 **21 项通过**（59.54 秒），文件为 `test_agent_multimodal.py`、`test_agent_checkpoint.py`、`test_agent_vertical.py`、`test_diet_planning_agent_api.py`、`test_agent_bootstrap.py`。使用 `tests/run_pg.py --env-file .env.test.example`，只访问独立 55432 测试库。
- Playwright `agent.spec.ts` **7 项通过**（29.7 秒），覆盖图片上传/失败重试、文字分析、追问/修正、租户隔离及偏好。独立测试端口为前端 5198、后端 8017、管理前端 5199，`LANGFUSE_ENVIRONMENT=test`。
- Ruff、mypy（145 个源文件）与 `git diff --check` 通过。没有修改 E2E 断言或评测阈值，没有运行整个仓库全部测试或生产压测。

## 浏览器和实际 Langfuse 验收

先尝试 Codex 内置浏览器，页面要求重新登录；随后通过 Codex 浏览器工具使用现有 Chrome 登录上下文完成实际产品页面交互，没有复制 Token、直接写数据库或调用内部函数代替上传。

在 `/app/analyze` 点击“从相册选择”，通过文件选择器上传本轮生成、不含个人信息的 640×480 合成餐盘 PNG。真实 Qwen3-VL-Plus 返回“米粥”、估重 250 克、置信度 0.9；页面显示已理解项目，随后因目录无精确匹配要求选择候选。本轮未选择不确定候选，也未保存餐食记录。这次仅验证识别与追踪链路，不证明合成图的识别准确率或克数准确性。

会话 `21c05cec-240c-46c2-9787-10c95f0b8137`；Trace `719d080266d630b17b9334ac35b4a88e`；视觉 Observation `600d95a10a477443`（北京时间 11:27:46）。Langfuse 页面及公开 API 一致显示：

```json
Input: {
  "mime_type": "image/png", "width": 640, "height": 480, "byte_size": 16461,
  "prompt_version": "vision-meal.v3", "schema_version": "vision-provider.v1"
}
Output: {
  "items": [{"food_name": "米粥", "estimated_grams": 250, "confidence": 0.9}]
}
```

实际调用仍是 Generation：输入/输出 Token 为 468/43，总计 511；耗时约 2.03 秒；人民币计量 `cost.cny=0.000898`。整条 Trace 为 29 个 Observations、一个根节点，无重复 ID、错误 Trace ID 或悬空父节点。检查完整返回的追踪内容，未发现 Base64、`data:image`、图片 URL/locator/摘要字段、上传文件名、源文件哈希或 Langfuse Secret Key。

证据：`/private/tmp/vision-trace-safe-input-output.png` 显示实际安全摘要与三个结果字段；`/private/tmp/vision-trace-safe-payload-audit.json` 保存已核对的安全摘要、计量及关联计数。测试图只用于本轮验收；没有上传个人餐食原图。
