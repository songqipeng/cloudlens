# CloudLens 架构与维护指南

## 从哪里开始

| 任务 | 主要入口 | 维护要点 |
|---|---|---|
| 新增业务接口 | [路由注册表](../web/backend/api/__init__.py) 和 [API v1](../web/backend/api/v1/) | 在 MODULES 中注册一次。路径前缀由模块声明，v1 是代码目录名 |
| 接入新云厂商 | [Provider 工厂](../cloudlens/core/provider_factory.py) 和 [厂商实现](../cloudlens/providers/) | SDK 在选择厂商后导入。区域覆盖仅作用于当前实例 |
| 修改成本计算 | [成本服务](../web/backend/services/cost_service.py) 和 [账单聚合](../cloudlens/core/billing/overview.py) | 先汇总再舍入，保留负数和零金额 |
| 查询账单 | [账单仓库](../web/backend/repositories/bill_repository.py) | 固定账号和账期，禁止用账号名模糊匹配 |
| 调整仪表盘 | [仪表盘服务](../web/backend/services/dashboard_service.py) 和 [资源成本估算](../web/backend/services/resource_cost.py) | 账期实付前的税前净额与规格估算分开核对 |
| 调整前端 | [页面](../web/frontend/app/_pages/) 和 [API 客户端](../web/frontend/lib/api.ts) | 账号路由以 /a/[account] 开头，跨账号请求不得合并 |
| 修改命令行 | [CLI 入口](../cloudlens/cli/main.py) 和 [命令](../cloudlens/cli/commands/) | 通过共享核心模块访问云账号、账单和资源 |

[FastAPI 主入口](../web/backend/main.py) 注册健康、业务、认证和备份路由。必需路由加载失败时启动会报错。
旧版业务模块保留 Python 导入兼容性。新增功能写入 v1 及服务层。
历史聚合文件 api_service.py 保留旧调用者需要的逻辑，不挂载到主应用。

## 成本数据流

1. 账号解析优先使用请求中的账号，缺省时读取上次使用的账号，再尝试首个已配置账号。显式指定的未知账号返回 404。
2. 成本服务按账号与账期读取缓存，再查本地 MySQL 的 bill_items。阿里云缺少本地数据时可调用 BSS。强制刷新概览或成本构成会跳过该账期的缓存和本地汇总。
3. 本地和 BSS 数据通过同一函数汇总 PretaxAmount。产品明细与总额分别舍入，明细之和可能存在分位差。
4. 环比和同比优先使用同期日账单，缺日数据时按该月天数折算，最多计算完整月份。月末与闰年按实际日历截断。
5. 本地只读核账可运行 `./cl bill overview --account <账号> --month 2026-09`。没有本地账单或数据库无法读取时命令会报错。资源估算仍使用 `./cl analyze cost`。

腾讯云使用配置的地域。BSS 和部分资源分析仅支持阿里云。新增厂商时分别验证账号识别、资源查询、区域遍历和账单来源。

## 配置与数据访问

- [运行配置](../cloudlens/runtime_config.py) 按进程环境、项目 .env.local、项目 .env、用户 ~/.cloudlens/.env 的顺序补齐缺失项。容器只能读取已挂载的文件。
- MySQL 优先使用显式参数，其次是 CLOUDLENS_DATABASE__MYSQL_*，最后是 MYSQL_*。连接池大小可用 CLOUDLENS_DATABASE__POOL_SIZE 或 MYSQL_POOL_SIZE 设置。
- [数据库工厂](../cloudlens/core/database.py) 按完整连接配置复用连接池。显式事务必须在同一工作线程内完成，事务结束归还连接。跨批次插入失败会回滚本次导入，准备阶段无法转换的行仍计入跳过数。
- 账单缓存默认 86400 秒，可通过 CLOUDLENS_CACHE__BILL_TTL 调整。缓存装饰器按函数参数和账号区分结果。清理缓存时指定账号和数据类型。
- [调度示例](../config/schedules.yaml.example) 需复制为项目根目录下的 schedules.yaml，修改账号并启用需要的任务。仅使用可信命令。运行 `./cl scheduler --config schedules.yaml` 或 `python scripts/daemon.py`，同一配置只启动一个执行器。后台 APScheduler 入口共用配置校验，支持任务历史和通知。跨调度器建议用 mon 等英文星期名，避免数字星期约定不同。

## 本地验证

在仓库根目录执行以下命令。前台回归需要已有本地账号和 E2E_AUTH_USERNAME、E2E_AUTH_PASSWORD、E2E_AUTH_ACCOUNT 环境变量。

```bash
docker compose -f docker-compose.dev.yml ps
curl -fsS http://localhost:8000/health
python -m pytest -o addopts='' tests/core tests/providers -q --cov=cloudlens.core.billing --cov-fail-under=60
cd web/frontend
npx tsc --noEmit
npx playwright test --project=chromium --headed tests/auth-flow.spec.ts tests/account-switch.spec.ts tests/local-full-regression.spec.ts
```

测试中的双账号切换使用模拟数据。省钱机会专项测试会刷新云资源扫描。历史设计与修复记录见[归档目录](archive/README.md)。
