# 文字模型

[接口定义](ports.py)将餐食解析和补估拆成 `parse_meal`、`estimate_foods`。餐食回放只需这两种操作。完整接口还包括 `suggest_meals`、`apply_correction` 和 `generate_weekly_review`。

[DeepSeek 适配器](deepseek.py)接收受限输入，按[独立 DTO](dto.py)校验响应，记录用量和费用估算。整份数值属于模型估算，后续由[营养工具](../../nutrition/README.md)校验。周复盘只接收去标识的汇总事实。模型无权保存餐食、更新策略或修改统计事实。

[工厂](factory.py)校验启用状态、型号、凭据和价格快照。测试使用[可编程替身](fake.py)，无需真实密钥。不要在异常和日志中回显原始请求或响应。依赖兼容性证据见[供应链记录](../../../supply-chain-evidence.json)。
