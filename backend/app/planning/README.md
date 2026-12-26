# 个人资料、目标和一日餐单

[PlanningService](service.py)检查输入、计算目标并判断整日餐单是否符合约束。资料由用户显式保存。完成投影记录可供看板使用的目标及其版本，资料变化会影响目标资格。

[餐单工具](../agent/tools.py)接收模型给出的名称、做法、配料、克数及整份估算，检查餐次集合和排除项。单餐调整时只替换指定餐次。[匹配规则](selection.py)用于名称和排除项检查，[重复检查](variety.py)结合[按用户读取的历史](archive_service.py)控制相似搭配。模型提供的配料可能不完整，不能承诺过敏安全。

## 计划存档

- [存档服务](archive_service.py)负责日期归属、版本去重和删除。完成写入由 Agent 服务与运行状态统一提交。
- [仓储](archive_repository.py)读取本人统计时区，锁定用户行以串行化存档，并通过线程和事件判断能否调整。历史版本独立于检查点保存。
- [存档接口](archive_api.py)提供今日、历史、指定版本和删除操作。[记录服务](../records/service.py)通过自己的仓储读取本人计划与版本，用户确认后才计入实际摄入。

详见[生成与去重](../../../docs/learning/feature-daily-planning.md)、[局部调整](../../../docs/learning/feature-plan-adjustment.md)和[计划存档](../../../docs/learning/feature-plan-archive.md)。
