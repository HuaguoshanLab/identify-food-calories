# 饮食健康 Agent 开发约定

用户通过图片或文字描述饮食。信息不足时追问，通过受控工具计算和校验营养数据，用户确认后保存餐食。饮食规划结合目标和长期偏好生成可调整餐单。

## 开发与验证

- 常规变更直接实施，按影响范围运行测试、静态检查、构建或页面验证。修复缺陷时尽量先复现，交付时说明结果和未覆盖的风险。
- 涉及认证、权限、核心数据模型、图片安全、Agent 状态机、营养计算、Provider 费用或长期记忆隔离时，先明确威胁、失败模式、回滚和验证方法。
- 不通过删测、跳过检查、放宽断言或降低冻结评测阈值消除失败。改变测试、CI、安全规则或评测基线时，说明业务依据和替代保护。未经冻结评测和安全测试，不宣称达成指标。

## 页面验收

- 文案和局部样式检查实际渲染及受影响的状态。交互、路由、上传或跨端流程变化时，在浏览器中走真实页面和公开 API，覆盖成功路径和相关异常、空态。记录访问路径、结果及受阻原因。
- 真实浏览器中的 Playwright 用例覆盖同一路径和断言时可直接采用。保留自动化测试门禁，未覆盖的交互再补验。不能用模拟响应、直接写库、伪造 token、调用内部函数或单张截图代替真实链路验收。

## Approved Stack

### Frontend

- React、TypeScript、Vite、React Router、TanStack Query
- Tailwind CSS、shadcn/ui Base UI、React Hook Form、Zod
- Vitest、Testing Library、MSW、Playwright

### Backend and Agent

- Python 3.12+、FastAPI、Pydantic
- LangGraph + PostgreSQL Checkpointer
- SQLAlchemy 2、Alembic、PostgreSQL、pgvector
- Mem0（仅长期偏好，不是权威业务存储）
- pytest、HTTPX

### Models

- DeepSeek：文本推理、规划和工具选择。
- Qwen-VL：食物图片理解。
- 万相是图像生成/编辑模型，不用于食物识别。
- 所有模型必须通过 Provider 接口调用，并有 Fake Provider 供测试。

## Architecture Rules

- 保持同级独立的 `frontend/`、`backend/` 和 `admin-frontend/`；不得改为 Next.js 单体，也不得把后台页面塞进用户 H5。
- v1 使用模块化单体，不引入微服务、Kafka 或 Kubernetes。
- Agent 编排保持统一路由和餐食分析、饮食规划两条独立流程；当前使用业务状态机与 LangGraph PostgreSQL Checkpointer。
- Agent 编排层只能通过工具调用领域服务，不得直接查询数据库。
- 后端依赖方向：API → Application/Service → Repository → Model；Schema、LangGraph State 和 Provider DTO 必须分离。
- 营养查询、热量计算、目标计算和结果校验必须是确定性工具；模型不得成为数值真相来源。
- PostgreSQL 保存权威业务数据；Checkpoint 保存短期图状态；Mem0 保存白名单长期偏好。
- 每个图必须有最大循环、最大工具调用、超时、成本和终止条件。
- 后台 API 必须在后端执行 RBAC，不能只靠前端隐藏菜单。
- 不记录原图、base64、密钥、完整模型思维链或不必要的敏感信息。

## Authentication and Security

- 邮箱密码认证；密码强哈希。
- 短期 access token 与 HttpOnly refresh token 分离；刷新令牌轮换、哈希保存、可撤销。
- 角色至少包含 `user`、`admin`；管理员操作写入审计日志。
- 图片必须通过 MIME、大小、像素和真实解码检查，剥离元数据并按策略删除。
- 所有健康建议是普通饮食参考，不提供医疗诊断或治疗。

## 工程约定

- 各应用按所属 `ARCHITECTURE.md` 确定代码位置与依赖方向，子级 `AGENTS.md` 补充本层约束。代码注释解释设计理由。
- 数据库 schema 变更通过 Alembic migration。API、模型输出、工具参数和 Graph State 做运行时校验。模型、提示词、工具、目录和计算规则保留版本标识。密钥只通过未提交的环境变量提供。

## 文档维护

- 只更新受影响的内容。项目入口见 [README](README.md)，场景与验收见[产品说明](docs/product.md)，待办见[发布缺口](docs/backlog.md)。启动、配置和测试命令维护在对应应用 README。
- 根目录和三个应用保留 README 与 AGENTS。新应用或业务模块根目录用 README 说明职责、关键入口和依赖例外。普通文件增删无需多级同步索引。
- 新增用户能力、改变后端关键链路或原文失实时才更新[学习文档](docs/learning/README.md)，新增或移动文档时同步导航。
- 教程按功能用通俗中文说明业务场景、能力、流程、关键函数和验证方法。侧重 AI 与后端，区分模型理解、工具计算、状态管理和业务存储。标明源码路径、代码删减、难点、常见错误和实际验证范围。
- 项目 README 保留架构图、状态图、时序图、启动与调试命令和面试深挖题。
