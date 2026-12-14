# Backend Develop Guideline

以下是[项目规则](../AGENTS.md)在本应用的补充。

## 架构

- 使用 Python 3.12+、FastAPI、Pydantic v2、SQLAlchemy 2 同步 Session 与 PostgreSQL。
- 路由只处理 HTTP 语义和响应映射。
- Repository 不决定密码规则、权限或 HTTP 状态码；Service 负责业务规则与多步骤事务边界。
- 不得创建无所有者的全局 `services/`、`repositories/`、`models/`、`schemas/` 或 `utils/` 目录。
- 业务 API 默认隔离；受保护资源路由只从 `auth.api` 获取 `AuthenticatedPrincipal`，不得导入其他业务模块的 `api.py`。Agent 图只能通过 `agent/tools.py` 调用领域能力。

## 安全

- 配置必须 fail closed；禁止测试自动回退到开发库或 SQLite。
- 密钥、密码、令牌、原图/base64、完整模型思维链不得写入代码、日志或响应。
- 生产环境必须使用强随机密钥、Secure Cookie、显式 CORS 源和真实邮件 Provider。

## 测试

- Service 使用 fake repository 单测，Repository 使用独立真实 PostgreSQL，API 使用 HTTPX 合约测试。
- Agent 图使用 Fake Provider 测试路由、interrupt/resume 与循环终止。
