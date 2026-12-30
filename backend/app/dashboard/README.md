# 摄入看板与周复盘

[看板接口](api.py)从登录身份取得用户。[查询层](repository.py)按用户和用餐本地日期聚合已确认、未删除的餐食，历史记录使用游标分页。看板只读取[记录模块](../records/README.md)保存的统计时区，目标区间通过[规划模块](../planning/README.md)提供的已完成计划查询，不从个人资料重新推算。

[看板服务](service.py)用统计时区确定今天和本周。默认复盘看本周，指定日期时只接受已结束周的周一。记录覆盖不足时直接返回统计。达到门槛后，通过[后台策略服务](../admin/service_runtime.py)检查准入，[复盘运行配置](weekly_review.py)将相同的策略版本用于费用检查和缓存。[复盘图](weekly_review_graph.py)只接收去标识的聚合事实，不读取个人资料、对话或 ORM 对象。通过校验的建议按用户、周、事实与版本缓存。服务在调用模型前提交占位记录，生成后单独提交结果。普通读取与刷新共用缓存，只有明确的暂时性失败可由用户主动重试，超时和结果未知时不重发。

清理历史运行时，只检查 `WeeklyReviewResult.agent_run_id` 的引用关系，仍有业务引用的运行予以保留。

[记录与看板](../../../docs/learning/feature-dashboard.md) · [周复盘的覆盖条件与缓存](../../../docs/learning/feature-weekly-review.md)
