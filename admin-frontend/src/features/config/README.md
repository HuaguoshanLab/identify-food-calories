# 模型服务配置

[配置页面](ConfigSummaryPage.tsx)展示文字理解和图片识别两项服务。文字模型策略由管理员确认，图片模型由后端环境管理。页面不展示密钥、供应商端点或原始响应。

[请求层](api/index.ts)分别读取服务摘要和当前策略。旧型号仅供历史读取。保存时提交理由、确认、`If-Match` 版本和 `Idempotency-Key`。发生 409 冲突时保留输入，重新读取当前策略后再核对。权限不足或登录过期时关闭编辑流程。

[配置测试](ConfigSummaryPage.test.tsx) · [模型策略教程](../../../../docs/learning/feature-runtime-operations.md)
