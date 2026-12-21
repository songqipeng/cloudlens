# S08-01 阿里云监控覆盖盘点 · 2026-12-20

按产品代码统计最近 30 天账单中不同的实例标识，再与同账号近期资源缓存按地域和实例核对。预付费资源本月可能没有交易，账单标识也可能代表汇总费用。公开文档保留采集覆盖和验证方法，具体数量见各自环境的查询结果。

## 采集与缺口

A 表示 [CloudMonitor](../cloudlens/core/monitor.py) 默认 7 天、每小时，需核验 cms:DescribeMetricList。B 表示 [独立分析器](../cloudlens/resource_modules) 默认 14 天，需核验 cms:DescribeMetricData。C 表示本次仅确认清单或账单证据，未确认连续采样窗口。各项还需相应产品的地域与资源列表、详情只读权限。权限列为待验证的读取需求，未实测 RAM 授权。代码可调用不代表已有有效样本。

| 产品代码 | 路径及指标 | 缺口与验收办法 |
|---|---|---|
| ecs | A CPU、内存、内外网双向速率、读写 IOPS | 对照主机监控插件、按方向复核网络，保留磁盘指标与 P95 |
| rds | A CPU、内存、连接、IOPS 使用率 | 对照实例存储量，模拟拒绝读取，禁止输出零峰值 |
| kvstore | B Redis 内存、连接、内网流量 | 对照规格带宽上限，分别验证进出方向与费用 |
| slb | A QPS、连接使用率、收发流量 | 按负载均衡类型核实命名空间，空样本不得作为零请求 |
| yundisk | C disk 挂载状态 | 按盘核对挂载与主机文件系统，另查 IOPS、吞吐，不能用 ECS 总值替代 |
| eip | B 入出流量 | 核对计费方向、单位和带宽上限，按日对账 |
| nat_gw | B NAT SNAT 连接 | 对照网关连接峰值、流量与关联 EIP，避免重复归因 |
| oss | B 容量、对象、请求、流量、延迟、错误 | 读桶生命周期与分层统计，核对取回和请求次数 |
| nas | B 容量、inode 使用率 | 补文件系统清单，对照容量及吞吐 |
| csk | B ACK 节点、内存请求与总量 | 核验集群标识及节点映射，补实际用量对照 |
| snapshot | C 快照清单 | 读取来源盘、时间、策略及容量，按保留规则验证 |
| ioburst | C 突发费用 | 读盘性能记录，按盘及时段核对突发用量 |
| cdt | C 流量账单 | 读流量明细，按地域、方向核对源资源 |
| alikafka | C | 读消息实例和消费组，验证吞吐、积压、存储 |
| emr | C | 读集群与作业，核对节点负载和运行时长 |
| sls | C | 读日志库统计，核对写入、索引、存储与保留天数 |
| arms | C | 读应用用量，核对调用量和采样量 |
| prometheus | C | 读工作区用量，核对写入样本及保留期 |
| grafana | C | 读工作区规格与订阅周期，核实计费单位 |
| cms | C | 读监控服务用量，对照实际计费项 |
| hdm | C | 按账单产品类型核实服务及关联数据库，读取用量复核 |
| rdc | C | 读组织订阅及用量，核实席位或执行量 |
| dm | C | 读发送统计，按日核对计费量 |
| alimail | C | 读邮箱订阅、席位及到期日，核对续费周期 |
| domain | C | 读域名清单、到期与续费订单，按事件验证 |

## 验证证据与 S08-02 顺序

1. 优先修复缺测误判。monitor.py 的请求异常与无数据均返回空列表，RDS 和 SLB 又把空列表及缺 Maximum 转成 0。使用真实零值、空响应、权限拒绝、未知指标、超时和部分样本分别测试；未知错误不得推断为不支持。
2. [ECS 扫描](../cloudlens/core/services/analysis_service.py) 经 IdleDetector 读取监控，[快照](../cloudlens/core/services/utilization.py) 只保留部分聚合值。抽样检查 ecs_util 缓存中的 CPU 与内存小时点数，时间戳连续性未验证。resource_monitoring_data 为 0 行，不能据此推断所有监控都为空。
3. 按账号、地域、资源、指标、时间戳核对原始点，分页补采并重复执行检查去重。对 7/30/90 天分别验证首尾、缺口、粒度与 P95；超出可查范围须标明实际覆盖。B 类逐个核实 API、命名空间及返回单位。C 类按计费模式使用事件或用量证据，不强制套用 CPU 指标。
4. 在授权账号中对照同地域同时间控制台样本，逐项记录有效、无样本、无权限、不支持、请求失败。此次未调用云端，线上验证留给采集任务。

复查本地范围可在只读事务内执行以下查询，先检查不同账号和旧缓存，避免直接累加。

```sql
SELECT product_code, COUNT(DISTINCT instance_id), MAX(billing_date)
FROM bill_items WHERE billing_date >= DATE_SUB((SELECT MAX(billing_date) FROM bill_items), INTERVAL 29 DAY)
GROUP BY product_code;
SELECT resource_type, JSON_LENGTH(data), created_at FROM resource_cache
WHERE resource_type REGEXP '^[a-z]{2,12}$' AND JSON_TYPE(data)='ARRAY';
SELECT created_at, JSON_EXTRACT(data,'$.days'), COUNT(*), MIN(cpu), MAX(cpu), MIN(mem), MAX(mem)
FROM resource_cache r, JSON_TABLE(r.data,'$.items[*]' COLUMNS(
cpu INT PATH '$.metrics.cpu_samples', mem INT PATH '$.metrics.memory_samples')) j
WHERE resource_type LIKE 'ecs_util_%' GROUP BY created_at, JSON_EXTRACT(data,'$.days');
```

## S08-02 · 2026-12-20 只读抽样与采集实现

按上表 A、B 类选择代表实例。下列每项都取得 168 个有效小时点，抽样结论仅适用于所测实例与窗口。NAS 使用 DescribeFileSystems 返回的文件系统 ID，账单标识未取到样本。NAT 的 SnatConnection 无点，采用实际返回数据的指标。

| 产品 | 通过 7 天抽样的指标 |
|---|---|
| ECS | CPU、内存、公网和内网双向速率、读写 IOPS |
| RDS | CpuUsage、MemoryUsage、ConnectionUsage、IOPSUsage、DiskUsage |
| Redis | CPU、内存、连接、双向内网带宽使用率、双向内网流量、UsedQPS |
| SLB | InstanceActiveConnection、InstanceNewConnection、InstanceTrafficRX、InstanceTrafficTX、Qps |
| EIP | net_rx.rate、net_tx.rate |
| OSS | TotalRequestCount |
| NAT | InBpsSum、SessionActiveConnection、ErrorPortAllocationCount |
| NAS | AlignedSize、IopsRead、IopsWrite、ThruputRead、ThruputWrite |

- ECS CPU 两台样本的 7/30/90 天点数分别为 168/492/492 和 168/720/2160。第一台重复查询 90 天仍为 492，不能确定缺测原因。第二台从长窗口复用短窗口。未对全部实例逐一补采。
- ACK 旧 acs_cs 的 memory_total 和 memory_request 请求失败，暂未接入该接口，不据此判断云产品本身不支持。集群指标待核实 Prometheus 数据源。C 类订单、清单、账单项目仍按业务证据核对。未将主机 IOPS 当作单盘容量。
- GET /api/resources/{resource_id}/metrics 支持 account、region、resource_type 和 days（1–90）。使用实际资源 ID，跨地域查询请传 region。返回截止时间 through、expected_samples、各指标的样本数与状态。complete 才展示平均值、峰值及小时均值的 P95。partial、no_samples、permission_denied、unsupported、request_failed 均不生成该指标的数值结论。权限拒绝与明确不支持用测试响应验证，通用 400 错误只记请求失败。
- 使用已有 MySQL resource_cache 按账号、凭据作用域、地域、命名空间、指标、维度及资源区分，按时间戳合并最近 90 天数据，缓存 100 天。资源详情接口与 ECS 扫描按需补采，无新增后台任务。缓存过期或清理后需重新从云端拉取。未迁移 resource_monitoring_data。既有独立分析器与旧报表不自动获得 90 天历史。
