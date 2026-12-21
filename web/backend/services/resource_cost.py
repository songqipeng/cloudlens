"""Instance cost estimates and BSS lookups shared by resource lists and dashboards."""

import logging
from datetime import datetime
from typing import Dict, Optional

from cloudlens.core.cache import CacheManager
from cloudlens.core.config import CloudAccount
from cloudlens.providers.aliyun.billing import query_instance_bill as _bss_query_instance_bill
from cloudlens.runtime_config import billing_ttl


def _get_billing_cycle_default() -> str:
    return datetime.now().strftime("%Y-%m")


def _get_cost_map_from_billing(
    resource_type: str, account_config: CloudAccount, billing_cycle: Optional[str] = None
) -> Dict[str, float]:
    if billing_cycle is None:
        billing_cycle = _get_billing_cycle_default()

    product_code_map = {
        "ecs": "ecs",
        "rds": "rds",
        "redis": "kvstore",
        "slb": "slb",
        "eip": "eip",
        "nat": "nat_gw",
        "nat_gw": "nat_gw",
        "yundisk": "yundisk",
        "disk": "yundisk",
        "snapshot": "snapshot",
        "oss": "oss",
        "nas": "nas",
    }
    product_code = product_code_map.get(resource_type)
    if not product_code:
        return {}

    expected_prefix_map = {
        "ecs": "i-",
        "rds": "rm-",
        "redis": "r-",
        "slb": "lb-",
        "eip": "eip-",
        "nat": "ngw-",
        "nat_gw": "ngw-",
        "yundisk": "d-",
        "disk": "d-",
        "snapshot": "s-",
    }
    expected_prefix = expected_prefix_map.get(resource_type)

    cache_manager = CacheManager(ttl_seconds=billing_ttl())
    cache_key = f"billing_cost_map_{resource_type}_{billing_cycle}"
    cached = cache_manager.get(resource_type=cache_key, account_name=account_config.name)
    if isinstance(cached, dict) and cached:
        return cached

    cost_map: Dict[str, float] = {}
    try:
        for sub_type in ("PayAsYouGo", "Subscription"):
            rows = _bss_query_instance_bill(account_config, billing_cycle, product_code, subscription_type=sub_type)
            for row in rows:
                instance_id = (
                    row.get("InstanceID") or row.get("InstanceId") or row.get("instanceId") or row.get("instance_id")
                )
                if not instance_id or (expected_prefix and not str(instance_id).startswith(expected_prefix)):
                    continue
                pretax = row.get("PretaxAmount")
                try:
                    pretax_f = float(pretax) if pretax is not None else 0.0
                except Exception:
                    pretax_f = 0.0
                if pretax_f > 0:
                    cost_map[instance_id] = float(cost_map.get(instance_id, 0.0) + pretax_f)
        cache_manager.set(resource_type=cache_key, account_name=account_config.name, data=cost_map)
        return cost_map
    except Exception:
        return {}


def _get_cost_map(resource_type: str, account_config: CloudAccount) -> Dict[str, float]:
    if account_config.provider != "aliyun":
        return {}
    cost_map = {}
    try:
        from cloudlens.resource_modules.cost_analyzer import CostAnalyzer

        cost_analyzer = CostAnalyzer(
            account_config.name, account_config.access_key_id, account_config.access_key_secret
        )
        billing_costs = _get_cost_map_from_billing(resource_type, account_config)
        for rid, mc in (billing_costs or {}).items():
            if rid and mc and mc > 0:
                cost_map[rid] = float(mc)

        costs = cost_analyzer.get_cost_from_discount_analyzer(resource_type)
        for c in costs:
            rid, mc = c.get("instance_id"), c.get("monthly_cost", 0)
            if rid and mc > 0 and rid not in cost_map:
                cost_map[rid] = float(mc)

        db_costs = cost_analyzer.get_cost_from_database(resource_type)
        for c in db_costs:
            rid, mc = c.get("instance_id"), c.get("monthly_cost", 0)
            if rid and mc > 0 and rid not in cost_map:
                cost_map[rid] = float(mc)
    except Exception:
        logging.getLogger(__name__).warning("成本估算数据不可用", exc_info=True)
    return cost_map


def _estimate_monthly_cost_from_spec(spec: str, resource_type: str = "ecs") -> float:
    cost_map = {
        "ecs.t5-lc1m1.small": 50,
        "ecs.t5-lc1m2.small": 80,
        "ecs.g6.large": 400,
        "ecs.g6.xlarge": 800,
        "rds.mysql.s1.small": 200,
        "rds.mysql.s2.large": 500,
        "redis.master.small.default": 150,
        "redis.master.mid.default": 300,
    }
    if spec in cost_map:
        return cost_map[spec]
    if resource_type == "ecs" and isinstance(spec, str) and spec.startswith("ecs."):
        parts = spec.split(".")
        if len(parts) >= 3:
            size = parts[-1].lower()
            size_mul = 1.0
            if size == "small":
                size_mul = 0.25
            elif size == "medium":
                size_mul = 0.5
            elif size == "large":
                size_mul = 1.0
            elif size == "xlarge":
                size_mul = 2.0
            else:
                import re

                m = re.match(r"^(\d+)xlarge$", size)
                if m:
                    size_mul = max(1.0, float(m.group(1)) * 2.0)
            return round(320.0 * size_mul, 2)
    return 300 if resource_type == "ecs" else (400 if resource_type == "rds" else 200)


def _estimate_monthly_cost(resource) -> float:
    spec = getattr(resource, "spec", None) or ""
    resource_type = "ecs"
    if hasattr(resource, "resource_type"):
        rt = resource.resource_type.value if hasattr(resource.resource_type, "value") else str(resource.resource_type)
        if "rds" in rt.lower():
            resource_type = "rds"
        elif "redis" in rt.lower():
            resource_type = "redis"
    return _estimate_monthly_cost_from_spec(spec, resource_type)
