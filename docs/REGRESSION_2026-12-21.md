# CloudLens 回归与走查报告

**2026 年 12 月 21 日 · 本地开发环境 · 结论为主流程通过，生产验收仍有缺口**

测试对象是基于 `0540f14` 的现场工作区，开始时有 299 条 Git 状态记录，包含未提交的 S08–S11 实现。复现须使用相同工作区与数据。后端、前端、MySQL 和 Redis 使用本机开发容器。生产包在隔离副本构建，Chrome 连接本地开发服务。未做生产发布。

## 1. 结果及范围

| 层次 | 最终结果 | 怎么验证 |
|---|---|---|
| Python 主套件 | 513 通过，1 跳过 | 核心、云适配、资源模块、Web、集成、工具、CLI 流程、分析器注册。计费包行覆盖率 82.59%，门槛 60%，仅限 cloudlens.core.billing |
| 补充测试 | 15 通过 | 账号与仓库重构、进度管理 4 项，开发库执行计划、索引及查询、命令入口及扫描进度 11 项 |
| CLI | 51 个帮助入口通过 | 递归执行根命令及子命令的 --help，检查退出码和 Usage。业务路径另有 18 个隔离用例，含在主套件中 |
| 前端逻辑 | 11 通过 | 请求合并、账号隔离、异常重试、承诺折扣试算、OSS、续订日历 |
| Chrome 与接口 | 43 个不同用例最终通过 | 主回归 5，其他跨页流程 10，角色和专项页面 20，错误展示与折扣审计等 7，省钱扫描接口 1。包含模拟响应与真实本地请求，复测按用例去重 |
| 交付检查 | 类型检查、生产构建通过 | 初次离线构建取不到 Google 字体，联网复测通过。仍有中间件迁移提示、浏览器映射数据过期及依赖弃用警告 |

**未通过生产验收的范围**包括真实机器人收件与重试、外部 ERP 和身份源、跨云真实账单、云变配、真实锁账、故障切换和并发压力。真实阿里云凭证用例按条件跳过。CLI 帮助能打开不证明具备云上执行权限。旧版演示录屏、独立探测脚本及有写入副作用的脚本未作为本次通过项。

## 2. 逐项走查

| 用户路径 | 检查结果及证据边界 |
|---|---|
| 未登录访问 → 登录 → 切换账号 → 退出 | 登录门禁、A/B 切换后链接和金额、退出流程通过。旧错误展示用例允许停留在登录页，不能证明登录后所有错误文案均正确 |
| 仪表盘 → 自定义看板 → 资源 | 24 个账号下页面路由均有到达或重定向检查，另测企业工作台与登录。自定义看板详情使用隔离数据。12 个资源类别切换，ECS 从列表进入详情并校验账号与类型。其余类型没有逐实例走遍 |
| 成本 → 透视 → 归因 → 趋势 | 切换时间范围、中文与英文导航、追踪批量续订。对照已匹配子订单，区分入账、摊销与支付 |
| 折扣分析 → 6 个标签 → 高级分析 | 切换 4 个时间范围。核验季度和年度等式、累计值、商品、移动平均、订阅差异及页面数字。样本覆盖 16 个月、6 季度、2 年、5 个非空区域 |
| 经营分析与月结 | 真实读取月账、合同、资金、业务核算和导出。提交年度预算、计划、发票、业务归属时使用隔离响应。旧预算链接保留账号并跳转 |
| 省钱机会 → 治理 → 收益 | 合同列表、强制刷新省钱扫描、HTML 报告合计耗时 40.8 秒。检查降配保护、资源包、快照、云盘、跟进、审批。扫描成功只证明接口返回，未逐云验证可观测性 |
| 企业工作台 | 验证六角色、通知预览、同步、差异追查、双审申请、分派与回滚。外部系统和执行动作采用隔离数据，无真实消息或资源变更 |
| 决策中心 | 跨域追问、历史重查、合同条款筛选、经营报告、半年比较及六期回测通过。旧聊天助手只查显示和开合 |
| 其他页面 | 告警、预算、虚拟标签、安全、CIS、报告、设置、账号管理均检查渲染或关键入口，未提交真实配置 |

## 3. 财务交叉核验

1. 从 2026 年 1 至 12 月逐月读取报表，11 个完整月，12 月进行中。分别核对部门入账、项目入账与账单净额，部门摊销、项目摊销与资源成本。**48 组差额均小于 0.0001 元**。汇总守恒不能证明每个业务归属都正确。
2. 以 12 月为锚点导出月、季、年报。Excel 总览的成本、账单、扣款、发票、单位成本共 80 个单元格与逐月接口核对，包含缺值。PDF 分别 2、6、22 页，每页有标题，已知总览金额按四位小数检索命中。金额文本检查不验证每个数字所在行或视觉分页。
3. 区域分类与累计折扣相差约 0.66%。底表中空地区且折扣非零的行恰好解释差额。区域查询排除空地区，累计查询包含，且默认时间范围并非始终相同。不能据此判定供应商违约。

## 4. 问题、影响和复验标准

| 优先级 | 复现与影响 | 状态及验收建议 |
|---|---|---|
| P1 | 同账号比较区域排行和累计折扣，7 行未显示在区域内。当前自动测试在差异超过 5% 才警告 | 待改进。统一期间、币种和过滤条件，单列无地区条目，按底表精度对齐后再展示到分，并检查已解释的差额 |
| P1 | 仪表盘趋势选全部，上方仍显示近 30 日摘要，标题混用成本、支出和净额。集中续订容易被当作持续开销 | 待改进。卡片标注入账口径、独立期间和截至日，支持跳转核对服务期成本和扣款。用 12 月 16 日回放复验 |
| P1 | 三个旧角色用例失败。执行人和管理员的样本未分派，审计员新增对账历史读取不在预期中 | 已修正测试。增加本人、其他人、未分派、审批人、申请人的组合，仅有事件权限者允许读取历史。六角色重测通过，没有放宽产品权限 |
| P2 | 合同列表、扫描及 HTML 报告组合路径一次用时 40.8 秒 | 记录基线，尚未定位耗时分布。拆分扫描和页面等待，分别量冷启动、缓存命中与超时 |
| P2 | 隔离生产构建依赖在线字体 | 联网通过，离线风险保留。使用可分发本地字体后做断网构建复验 |

## 5. 复测方法

在内部测试环境配置本地登录、账号和数据库连接。测试包含 指定日期存在批量续订的固定样本，换账号时需一并换预期。日志保存在本机 `output/review-1221/`，不应将含账号的截图公开分享。

```bash
.venv/bin/python -m pytest -o addopts='' --import-mode=importlib -q -rs tests/core tests/providers tests/resource_modules tests/web tests/integration tests/utils tests/test_cli_flow.py tests/test_analyzer_registry.py --cov=cloudlens.core.billing --cov-report=term --cov-fail-under=60
.venv/bin/python -m pytest -o addopts='' --import-mode=importlib -q tests/test_api_refactoring.py tests/test_progress_feature.py::test_progress_manager
.venv/bin/python -m pytest -o addopts='' --import-mode=importlib -q tests/test_db_performance.py tests/test_cli_commands.py tests/test_scan_progress.py::test_progress_manager tests/test_scan_progress.py::test_progress_flow
cd web/frontend
npx tsc --noEmit --incremental false
npx playwright test tests/{api-wrapper,lab-model,oss-model,renewal-scenario}.spec.ts --project=chromium --trace=off
npx playwright test tests/{local-full-regression,account-switch,auth-flow,finance,operations,ownership,phase-five,savings-follow-up,ux-product-walkthrough,dashboard-error-display,full-tab-discount-audit,test-chatbot-display,savings-opportunities}.spec.ts --project=chromium --headed --trace=off --reporter=list
```

前端先设置 E2E_AUTH_USERNAME、E2E_AUTH_PASSWORD、E2E_AUTH_ACCOUNT。建议分批运行，使用不同输出目录。测试会读取已配置的资源数据并刷新扫描缓存。构建另在隔离副本运行 `npm run build -- --webpack`。本轮没有改动业务逻辑。
