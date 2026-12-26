# Agent 执行与恢复

[HTTP 入口](api.py)先核对用户归属和命令，再由[应用服务](service.py)管理会话、运行、幂等键、事件及调用计量。PostgreSQL 业务表负责这些事实。LangGraph 检查点用于恢复短期状态，不能替代正式记录。

## 从请求到报告

- [主图与子图](graph.py)按意图路由。餐食图解析文字或视觉观察，补估缺项并校验。规划图读取资料、计算目标、生成或调整餐次。两个流程分别维护[类型化状态](state.py)，在需要用户补答时中断。
- [工具](tools.py)连接营养、规划、长期偏好与个人上下文。图不直接查询数据库。节点 `catalog_and_nutrition` 保留历史名称，当前执行整份估算解析与复核。明确重量由[单位解析](weight.py)处理。
- 报告通过快照和安全事件提供给前端。分析完成后仍需[用户确认](../records/README.md)才记账。规划成功时通过 `PlanArchiveWriter` 写入[正式计划](../planning/README.md)，与运行完成状态统一提交。

## 资源与数据保留

[SessionWorker](session_worker.py)让同步账本操作和会话关闭在同一工作线程串行进行。[监督器](supervisor.py)管理运行租约、异步执行和[保留清理](retention.py)。模型与工具都有次数、时间和费用边界。

清理在锁定线程并复核版本后删除检查点，成功后提交事件清理和 `checkpoint_cleared_revision`，新版本仍可重新进入清理周期。仓储只检查餐食、目标投影和周复盘的外键引用，保留仍被引用的运行，不读取正式记录正文。

[文字分析](../../../docs/learning/feature-text-analysis.md) · [图片上传](../../../docs/learning/feature-image-analysis.md) · [追问恢复](../../../docs/learning/feature-clarification.md) · [运行追踪](../../../docs/learning/feature-observability.md)
