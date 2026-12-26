# 图片理解

[视觉接口](ports.py)只接收[安全校验](../../images/README.md)后的临时图片引用，返回经验证的多菜观察，不计算营养值。模型数据结构独立于 HTTP 接口、数据库和图状态。追踪、异常和公开数据不得包含图片字节、Base64、文件名、EXIF 或原始模型响应。

[工厂](factory.py)在测试环境固定使用 Fake，可模拟成功、结构无效和安全失败。生产环境要求 `VISION_PROVIDER_MODE=qwen`。配置前核对区域、业务空间、模型可用性和数据处理条款。`QWEN_API_KEY` 只通过未提交的环境变量提供。

[Qwen 适配器](qwen.py)在 `QWEN_BASE_URL` 后追加 `/chat/completions`，要求 JSON 输出并限制重试。使用 `QWEN_PRICE_SNAPSHOT_VERSION` 标记价格版本，按 `QWEN_UP_TO_*_CNY_PER_M` 配置每百万 token 的人民币分档估价。计量只保留受控的用量、估算成本和请求标识。

[图片识别教程](../../../../docs/learning/feature-image-analysis.md) · [后端模型配置](../../../README.md#模型配置与预算)
