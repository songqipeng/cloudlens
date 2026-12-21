import datetime
import logging
from typing import Any, Dict, List

from aliyunsdkcore.client import AcsClient

from cloudlens.core.config import CloudAccount
from cloudlens.core.services.metric_series import collect, fetch, number
from cloudlens.core.services.utilization import IO_METRICS

logger = logging.getLogger(__name__)


class UnsupportedProduct(ValueError):
    """No hourly collector configured for this product."""


class CloudMonitor:
    """阿里云云监控 (CMS) 客户端封装"""

    def __init__(self, account_config: CloudAccount, *, history=None, region=""):
        self.client = AcsClient(
            account_config.access_key_id,
            account_config.access_key_secret,
            "cn-hangzhou",  # CMS API 通常使用 cn-hangzhou 或与资源同地域，这里默认杭州即可
        )
        self.account_name = account_config.name
        self.history = history
        self.region = region
        self.scope = account_config.access_key_id

    def get_metric_statistics(
        self,
        namespace: str,
        metric_name: str,
        dimensions: str,
        start_time: datetime.datetime,
        end_time: datetime.datetime,
        period: int = 3600,  # 默认 1 小时精度
    ) -> List[Dict[str, Any]]:
        """
        获取监控数据统计值 (DescribeMetricList)

        Args:
            namespace: 命名空间 (e.g., acs_ecs_dashboard)
            metric_name: 指标名称 (e.g., CPUUtilization)
            dimensions: 维度 (JSON string, e.g., [{"instanceId": "i-xxx"}])
            start_time: 开始时间
            end_time: 结束时间
            period: 聚合周期(秒)

        Returns:
            指标数据列表
        """
        if period <= 0:
            raise ValueError("period must be positive")
        rows, status = fetch(self.client, namespace, metric_name, dimensions, start_time, end_time, period)
        if status not in ("ok", "no_samples"):
            logger.warning("CMS %s/%s %s", namespace, metric_name, status)
        return rows

    @staticmethod
    def summarize_datapoints(datapoints):
        peaks = [number(p.get("Maximum")) for p in datapoints]
        averages = [number(p.get("Average")) for p in datapoints]
        values = [v for v in averages if v is not None]
        return max((v for v in peaks if v is not None), default=0.0), sum(values) / len(values) if values else None

    def _metrics(self, instance, days, namespace, names):
        end = datetime.datetime.now(datetime.timezone.utc).replace(minute=0, second=0, microsecond=0)
        result = {"period_days": days, "through": end.isoformat(), "expected_samples": days * 24}
        dimension = {"acs_oss_dashboard": "BucketName", "acs_nas": "fileSystemId"}.get(namespace, "instanceId")
        for metric, key in names.items():
            stats = collect(
                self.client,
                self.history,
                self.account_name,
                self.scope,
                self.region,
                namespace,
                metric,
                dimension,
                instance,
                end,
                days,
            )
            result[key + "_samples"] = stats["samples"]
            result[key + "_status"] = stats["status"]
            # Existing recommendation consumers only accept complete windows.
            for field, prefix in (("avg", "avg_"), ("peak", "max_"), ("p95", "p95_")):
                result[prefix + key] = stats[field] if stats["status"] == "complete" else None
        return result

    def get_ecs_metrics(self, instance_id: str, days: int = 7):
        return self._metrics(
            instance_id,
            days,
            "acs_ecs_dashboard",
            {
                "CPUUtilization": "cpu",
                "memory_usedutilization": "memory",
                "InternetInRate": "internet_in",
                "InternetOutRate": "internet_out",
                "IntranetInRate": "intranet_in",
                "IntranetOutRate": "intranet_out",
                "DiskReadIOPS": "disk_read_iops",
                "DiskWriteIOPS": "disk_write_iops",
                **{name:key for key,name in IO_METRICS.items()},
            },
        )

    def get_rds_metrics(self, instance_id: str, days: int = 7):
        return self._metrics(
            instance_id,
            days,
            "acs_rds_dashboard",
            {
                "CpuUsage": "cpu",
                "MemoryUsage": "memory",
                "ConnectionUsage": "connections",
                "IOPSUsage": "iops",
                "DiskUsage": "storage",
            },
        )

    def get_slb_metrics(self, load_balancer_id: str, days: int = 7):
        return self._metrics(
            load_balancer_id,
            days,
            "acs_slb_dashboard",
            {
                "Qps": "qps",
                "InstanceActiveConnection": "connections",
                "InstanceNewConnection": "new_connections",
                "InstanceTrafficRX": "traffic_in",
                "InstanceTrafficTX": "traffic_out",
            },
        )

    def resource_metrics(self, product, iid, days=7):
        from cloudlens.core.services.resource_review import RULES

        product = {"redis": "kvstore", "nat_gw": "nat"}.get(product, product)
        methods = {"ecs": self.get_ecs_metrics, "rds": self.get_rds_metrics, "slb": self.get_slb_metrics}
        if product in methods:
            return methods[product](iid, days)
        rules = dict(
            RULES,
            nat=("acs_nat_gateway", ("InBpsSum", "SessionActiveConnection", "ErrorPortAllocationCount")),
            nas=("acs_nas", ("AlignedSize", "IopsRead", "IopsWrite", "ThruputRead", "ThruputWrite")),
        )
        if product not in rules:
            raise UnsupportedProduct("不支持的资源类型")
        namespace, names = rules[product]
        return self._metrics(iid, days, namespace, {name: name for name in names})

    def batch_get_metrics(
        self, resource_type: str, resource_ids: List[str], days: int = 7
    ) -> Dict[str, Dict[str, Any]]:
        """
        批量获取多个资源的监控指标

        Args:
            resource_type: 资源类型 ("ecs", "rds", "slb")
            resource_ids: 资源 ID 列表
            days: 查询天数，默认 7 天

        Returns:
            Dict: { "resource_id": { "max_cpu": 12.5, ... }, ... }
        """
        results = {}

        for resource_id in resource_ids:
            try:
                results[resource_id] = self.resource_metrics(resource_type, resource_id, days)
            except Exception as e:
                logger.error(f"获取资源 {resource_id} 的监控指标失败: {e}")
                results[resource_id] = {}

        return results
