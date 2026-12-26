# 用户端基础组件

这里封装 shadcn 官方 Base UI 原语。共享样式引用 [styles.css](../../styles.css) 的语义变量，类名合并通过 [cn](utils.ts)。不请求 API，不读取认证状态，也不承载餐食或计划规则。

新增原语只使用已批准的官方来源。本地适配遵守 [H5 交互与无障碍规范](../../../../docs/ui/h5-design-guidelines.md)。验证重点见[组件测试](components.test.tsx)，包括弹窗焦点、Escape、错误提示和减少动效。
