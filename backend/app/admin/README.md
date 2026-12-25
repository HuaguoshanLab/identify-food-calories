# Admin Authorization Package

## 职责


## 允许依赖

- API 层只能处理 Bearer HTTP 语义，并调用认证与 admin Service。
- Service 只能通过 `AdminRepository` 读取用户、加锁和写入审计；它不依赖 FastAPI 或直接操作 Session。
- Repository 可以依赖 SQLAlchemy ORM；角色值以 `app.auth.models.UserRole` 为唯一枚举来源。

## 文件索引

| 路径 | 职责 |
|---|---|
| `__init__.py` | Python 包标识 |
| `models.py` | 角色提升、通用 append-only 审计、草稿/review/immutable publication、active pointer 与 eligibility history ORM 映射 |
| `ports.py` | Service 所需 flush-only 草稿、review/publication、受控名称/job、候选目录引用、pointer 与最新 eligibility 持久化能力协议 |
| `api.py` | `/api/v1/admin/probe`、`/users`、`/roles`、`/runtime-config`、`/audit`、草稿生命周期及候选 CSV/批量操作 HTTP 翻译 |
| `cli.py` | 显式管理员 bootstrap/promote 命令 |
| `catalog_csv.py` | UTF-8 CSV 模板、500 条/1 MB 导入校验、错误行号与防公式执行导出；无 HTTP/数据库依赖 |
| `recipe_csv.py` | 管理成品菜候选的中文 CSV 模板、500 条/1 MB 行级校验和防公式导出；无 HTTP/数据库依赖 |

## 系统管理

权限与角色变更由 service_access.py 负责，运行与操作审计由 service_reporting.py 提供，模型策略由 service_runtime.py 管理。普通注册不验证邮箱，管理员提升仍需已验证的邮箱。首次本地配置见[项目启动文档](../../../README.md)。
