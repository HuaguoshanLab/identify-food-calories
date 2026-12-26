# MealNote · 多模态饮食记录与规划

拍照或写下吃了什么，补充不清楚的份量和做法，核对后保存。也可以根据个人目标和偏好生成一日餐单，只换其中一餐，吃完再按实际份量记账。

**估算、计划和摄入分开管理。** Qwen 识别图片，DeepSeek 估算整份营养并生成餐单。后端校验数值、按重量换算、汇总和计算目标。只有明确确认的餐食才计入看板。估算会有误差，仅供日常饮食参考。

[文档导航](docs/README.md) · [产品与验收条件](docs/product.md) · [功能教程](docs/learning/README.md) · [发布缺口](docs/backlog.md)

## 本地启动

需要 Docker Compose、uv、Python 3.12 和 Node.js 22.12 以上。下面的命令从仓库根目录执行，适用于 macOS 和 Linux。

**已完成初始化**，直接运行以下命令。拉取包含新迁移的代码后，先按[已有数据库升级说明](backend/README.md#已有数据库升级)检查版本和备份。

```bash
python3 dev.py
```

[启动脚本](dev.py)会等待开发库和 Mailpit 就绪，再启动三个支持热更新的应用。按 Ctrl+C 停止应用。需要停止基础设施时执行 `docker compose stop postgres mailpit`。已自行启动依赖时可用 `python3 dev.py --skip-infra`。

| 入口 | 用途 |
|---|---|
| [用户端](http://127.0.0.1:5178/) | 注册、分析、记录、计划、我的 |
| [管理后台](http://127.0.0.1:5179/) | 运行概览、审计、模型策略、用户与角色 |
| [API 文档](http://127.0.0.1:8000/api/docs) · [就绪检查](http://127.0.0.1:8000/api/v1/ready) | 确认接口、运行时及数据库版本 |
| [Mailpit](http://127.0.0.1:8025/) | 本地查看密码重置邮件，SMTP 端口 1025 |

**首次启动**，先安装两个前端的依赖，再按[后端初始化](backend/README.md#首次初始化)完成环境配置、数据库、管理员和模型策略设置。最后回到根目录启动。

```bash
npm ci --prefix frontend
npm ci --prefix admin-frontend
docker compose up -d --wait postgres mailpit
```

开发库 `food_agent_dev` 使用 5432，隔离测试库 `food_agent_test` 使用 55432。启动脚本不安装依赖，也不执行迁移。已启用追踪时，另行启动[本地 Langfuse](docs/learning/feature-observability.md)。

## 架构

```mermaid
flowchart LR
    H5[用户端] --> API[FastAPI]
    Admin[管理后台] --> API
    API --> S[应用服务与权限校验]
    S --> R[仓储]
    R --> DB[(PostgreSQL)]
    S --> G[LangGraph 餐食分析与饮食规划]
    G --> P[模型接口与测试替身]
    G --> T[受控工具]
    T --> D[营养校验、规划与个人上下文]
    G --> C[(PostgreSQL Checkpointer)]
    D --> M[长期偏好账本与可选 Mem0 副本]
```

两个前端独立构建。后端按业务模块划分，业务记录保存在 PostgreSQL，检查点用于恢复对话。具体边界见[用户端架构](frontend/ARCHITECTURE.md)、[后端架构](backend/ARCHITECTURE.md)和[后台架构](admin-frontend/ARCHITECTURE.md)。

### 分析状态

下图按用户能看到的[会话状态](backend/app/agent/api.py)描述主要分支。一次补答或更正会在原会话中开始新一轮处理。

```mermaid
stateDiagram-v2
    [*] --> partial : 提交文字或图片
    partial --> waiting : 需要补充
    waiting --> partial : 回答追问
    partial --> completed : 生成报告
    completed --> partial : 保存前更正
    partial --> retryable : 执行失败
    retryable --> partial : 允许重试时重新提交
    partial --> terminal : 达到限制
    completed --> [*]
    terminal --> [*]
```

### 从分析到确认保存

```mermaid
sequenceDiagram
    actor U as 用户
    participant H as 用户端
    participant A as 后端与餐食图
    participant C as 检查点
    participant R as 餐食记录服务
    U->>H: 描述一餐
    H->>A: 创建会话并订阅事件
    A->>A: 解析、估算、校验
    opt 必须追问
        A->>C: 保存中断状态
        A-->>H: 返回待确认的问题
        U->>H: 补充份量或做法
        H->>A: 提交原会话的补答
        A->>C: 恢复并校验受影响项
    end
    A-->>H: 可核对的报告
    U->>H: 确认保存
    H->>R: 提交会话、报告版本和幂等键
    R->>R: 复核归属与报告，写入餐食快照
    R-->>H: 返回正式记录
```

另一条路径是[从今日计划记餐](docs/learning/feature-meal-records.md)。生成或调整计划只产生计划版本，用户点「我吃了」并确认后才产生实际摄入。

## 调试与验收

```bash
curl -fsS http://127.0.0.1:8000/api/v1/health
curl -fsS http://127.0.0.1:8000/api/v1/ready
docker compose ps
```

存活检查成功而就绪检查返回 503 时，检查迁移版本、检查点表和运行时初始化。若就绪正常但分析请求被拒绝，核对管理后台的模型策略、启用状态和预算。其他问题可用响应头 `X-Request-ID` [关联运行日志](docs/learning/feature-operational-logging.md)。

- [后端](backend/README.md) · [用户端](frontend/README.md) · [管理后台](admin-frontend/README.md) 各自维护构建、测试和调试命令。
- [质量工作流](.github/workflows/README.md)覆盖指定自动化路径。[离线回归](backend/evals/README.md)验证固定输入下的行为，真实请求和浏览器证据按日期查阅[验收记录](docs/verification/README.md)。
- [应用容器](docker-compose.app.yml)使用独立数据库。部署、备份和恢复注意事项见[部署说明](backend/README.md#容器部署与恢复)。

## 面试深挖

1. [追问与恢复](docs/learning/feature-clarification.md)中，浏览器断线和图等待补答有什么区别？如何避免重复执行？
2. [修改重量](docs/learning/feature-nutrition.md)时，为什么要保留原始份量快照？修改做法还能沿用它吗？
3. [计划存档](docs/learning/feature-plan-archive.md)和[实际摄入](docs/learning/feature-meal-records.md)怎样分别处理历史版本、并发确认和撤销？
4. [模型策略](docs/learning/feature-runtime-operations.md)变更后，怎样查清一次旧运行的预算和失败原因，又不暴露原始输入？
