# H5 视觉回归快照

当前餐食与图片分析候选入口分别使用 `analyze-meal-candidate-430-*` 和 `analyze-image-candidate-430-*`。本次命名迁移只复制或移动原始 PNG 字节，没有重新截图、改变比较阈值或更新正式基线。

`phase2-visual-approval.json` 是历史人工审批记录，字段、路径与 hash 保留原样；它引用的 `analyze-phase2-candidate-430-chromium-darwin.png` 必须继续保留。新的餐食候选文件是该图的逐字节副本。历史文件名含 phase 不代表仍有旧业务入口，不要为清理名称而删除审批链。

历史审批只证明当时记录的 SHA-256 获得确认，不代表后续页面或截图自动获得批准。`analyze-430-*` 正式基线不因候选重命名而改变。
