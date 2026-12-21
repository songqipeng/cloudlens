"""Quote-only comparisons for single-zone Redis community standard HA."""

import json
import re
from datetime import datetime, timedelta
from decimal import Decimal
from math import floor, isfinite

from cloudlens.core.bill_sync import TZ
from cloudlens.core.services.metric_series import collect
from cloudlens.core.services.resource_review import RULES

WINDOWS = (7, 30, 90)
DIRECTIONS = ("IntranetIn", "IntranetOut")
RATIOS = ("IntranetInRatio", "IntranetOutRatio")

# https://help.aliyun.com/zh/redis/product-overview/notice-increase-the-default-bandwidth-of-the-redis-community-cloud
BANDWIDTH = {
    "redis.shard.small.ce": 48,
    "redis.shard.mid.ce": 96,
    "redis.shard.large.ce": 96,
    "redis.shard.xlarge.ce": 96,
    "redis.shard.2xlarge.ce": 96,
}


def candidates(response, current):
    def walk(node, path):
        if isinstance(node, list):
            for child in node:
                yield from walk(child, path)
        elif isinstance(node, dict):
            fields = {**path, **{k: v for k, v in node.items() if isinstance(v, (int, str))}}
            if "InstanceClass" in node:
                yield fields
            for child in node.values():
                if isinstance(child, (dict, list)):
                    yield from walk(child, fields)

    expected = dict(
        ZoneId=current["ZoneId"],
        Engine="redis",
        EditionType="Community",
        Version=current["EngineVersion"],
        Architecture="non_cluster",
        SupportedNodeType="1",
    )
    result = {}
    for item in walk(response.get("AvailableZones"), {}):
        if any(item.get(k) != v for k, v in expected.items()):
            continue
        sku = item["InstanceClass"]
        capacity = str(item.get("Capacity", ""))
        if (
            sku not in BANDWIDTH
            or sku == current.get("InstanceClass")
            or not capacity.isdecimal()
            or not 0 < int(capacity) < int(current["Capacity"])
        ):
            continue
        limits = re.search(r"QPS:(\d+)\s+Connections:(\d+)", item.get("InstanceClassRemark") or "")
        if not limits or min(map(int, limits.groups())) <= 0:
            continue
        result[sku] = dict(
            sku=sku,
            memory=int(item["Capacity"]),
            qps=int(limits[1]),
            connections=int(limits[2]),
            bandwidth=BANDWIDTH[sku],
        )
    return sorted(result.values(), key=lambda v: -v["memory"])


def evaluate(current, target, metrics):
    keys = ("CpuUsage", "MemoryUsage", "ConnectionUsage", "UsedQPS", *DIRECTIONS)
    peak = {}
    for key in keys:
        point = metrics.get(key, {})
        v = point.get("peak")
        if (
            point.get("hours") != 168
            or not isinstance(v, (float, int))
            or not isfinite(v)
            or v < 0
            or (key.endswith("Usage") and v > 100)
        ):
            return {"risk": ["missing"]}
        peak[key] = v
    return project(current, target, peak)


def project(current, target, peak):
    ratios = dict(
        memory=peak["MemoryUsage"] * int(current["Capacity"]) / target["memory"],
        connections=peak["ConnectionUsage"] * int(current["Connections"]) / target["connections"],
        qps=100 * peak["UsedQPS"] / target["qps"],
        bandwidth=100 * max(peak[k] for k in DIRECTIONS) / (1024**2 * target["bandwidth"]),
    )
    risk = [k for k, v in ratios.items() if v >= 80]
    if peak["CpuUsage"] >= 30:
        risk.append("cpu")
    return dict(risk=risk, ratios=ratios)


def observe(config, region, iid, through):
    from cloudlens.core.cache import CacheManager
    from cloudlens.core.monitor import CloudMonitor

    end = datetime.combine(through + timedelta(days=1), datetime.min.time(), TZ)
    namespace, names = RULES["kvstore"]
    cache = CacheManager(ttl_seconds=100 * 86400)
    client = CloudMonitor(config).client
    return {
        days: {
            name: collect(
                client, cache, config.name, config.access_key_id, region, namespace, name, "instanceId", iid, end, days
            )
            for name in names
        }
        for days in reversed(WINDOWS)
    }


def assess_windows(current, bandwidth, windows, choices):
    """Require complete windows before selecting a smaller shape or add-on."""
    maximum = {}
    missing = []
    for name in RULES["kvstore"][1]:
        for days in WINDOWS:
            sample = windows.get(days, {}).get(name, {})
            v = sample.get("peak")
            if (
                sample.get("status") != "complete"
                or sample.get("samples") != days * 24
                or not isinstance(v, (int, float))
                or not isfinite(v)
                or v < 0
                or (name.endswith("Usage") and v > 100)
            ):
                missing.append(name)
                continue
            maximum[name] = max(maximum.get(name, 0), v)
    # Keep observed overages even when another window is incomplete.
    rate = max((maximum.get(k, 0) for k in DIRECTIONS)) / 1024**2
    observed = max([100 * rate / bandwidth] + [maximum.get(k, 0) for k in RATIOS])
    blocked = observed >= 80 or any(k in missing for k in (*DIRECTIONS, *RATIOS))
    current_risks = [
        label
        for label, key in (("memory", "MemoryUsage"), ("connections", "ConnectionUsage"))
        if maximum.get(key, 0) >= 80
    ]
    if observed >= 80:
        current_risks.append("bandwidth")
    if maximum.get("CpuUsage", 0) >= 30:
        current_risks.append("cpu")
    for item in choices:
        item.pop("ratios", None)
        if missing:
            item.update(risk=["missing"])
        else:
            item.update(project(current, item, maximum))
        for risk in current_risks:
            if risk not in item["risk"]:
                item["risk"].append(risk)
    return dict(
        missing=list(dict.fromkeys(missing)),
        risks=current_risks,
        blocked=blocked,
        peak_mbps=rate if all(k in maximum for k in DIRECTIONS) else None,
        minimum_mbps=None if any(k in missing for k in (*DIRECTIONS, *RATIOS)) else floor(rate / 0.8) + 1,
    )


def recommend(choices):
    safe = [
        c
        for c in choices
        if not c["risk"]
        and c.get("monthly") is not None
        and c["monthly"] > 0
        and c.get("settlement") is not None
        and c["settlement"] <= 0
    ]
    return max(safe, key=lambda c: (c["monthly"], c["memory"]))["sku"] if safe else None


def quote(client, current, sku, change=False):
    from aliyunsdkr_kvstore.request.v20150101.DescribePriceRequest import DescribePriceRequest

    req = DescribePriceRequest()
    req.set_ZoneId(current["ZoneId"])
    req.set_EngineVersion(current["EngineVersion"])
    req.set_ChargeType("PrePaid")
    req.set_Quantity(1)
    req.set_NodeType("MASTER_SLAVE")
    req.set_InstanceClass(sku)
    if change:
        req.set_OrderType("DOWNGRADE")
        req.set_InstanceId(current["InstanceId"])
    else:
        req.set_OrderType("BUY")
        req.set_Period(1)
    try:
        order = json.loads(client.do_action_with_exception(req))["Order"]
        price = Decimal(str(order["TradeAmount"]))
        if order["Currency"] == "CNY" and price.is_finite() and (change or price > 0):
            return price
    except Exception:
        return None


def compare(config, asset, through):
    from aliyunsdkcore.client import AcsClient
    from aliyunsdkr_kvstore.request.v20150101.DescribeAvailableResourceRequest import DescribeAvailableResourceRequest
    from aliyunsdkr_kvstore.request.v20150101.DescribeInstanceAttributeRequest import DescribeInstanceAttributeRequest
    from aliyunsdkr_kvstore.request.v20150101.DescribeIntranetAttributeRequest import DescribeIntranetAttributeRequest

    from cloudlens.core.framework_contract.parser import REGION_ALIASES

    iid = asset["instance"]
    region = next((a[1] for a in REGION_ALIASES.values() if asset["region"] in a), asset["region"])
    if not region or not re.fullmatch(r"[a-z]{2}-[a-z0-9-]+", region):
        return dict(reason="scope")
    client = AcsClient(config.access_key_id, config.access_key_secret, region)
    req = DescribeInstanceAttributeRequest()
    req.set_InstanceId(iid)
    x = json.loads(client.do_action_with_exception(req))["Instances"]["DBInstanceAttribute"][0]
    expected = dict(
        InstanceId=iid,
        RegionId=region,
        ArchitectureType="standard",
        NodeType="double",
        ChargeType="PrePaid",
        InstanceStatus="Normal",
        ZoneType="singlezone",
        Engine="Redis",
        ShardCount=1,
    )
    if (
        any(x.get(k) != v for k, v in expected.items())
        or x.get("InstanceClass") not in BANDWIDTH
        or str(x.get("HasRenewChangeOrder")).lower() != "false"
    ):
        return dict(reason="scope")
    req = DescribeIntranetAttributeRequest()
    req.set_InstanceId(iid)
    network = json.loads(client.do_action_with_exception(req))
    req = DescribeAvailableResourceRequest()
    req.set_InstanceId(iid)
    req.set_ZoneId(x["ZoneId"])
    req.set_OrderType("DOWNGRADE")
    choices = candidates(json.loads(client.do_action_with_exception(req)), x)
    bandwidth = int(network["IntranetBandwidth"])
    if min(bandwidth, int(x["Bandwidth"]), int(x["Connections"]), int(x["Capacity"])) <= 0:
        return dict(reason="scope")
    windows = observe(config, region, iid, through)
    assessment = assess_windows(x, bandwidth, windows, choices)
    base = quote(client, x, x["InstanceClass"])
    for item in choices:
        price = quote(client, x, item["sku"])
        diff = base - price if base is not None and price is not None else None
        item.update(
            price=price,
            monthly=diff,
            annual=diff * 12 if diff is not None else None,
            settlement=quote(client, x, item["sku"], True),
        )
    bandwidth_review = None
    if bandwidth > int(x["Bandwidth"]):
        from .redis_bandwidth import assess

        bandwidth_review = assess(config, iid, through, int(x["Bandwidth"]), int(network["IntranetBandwidth"]))
        for item in choices:
            if not bandwidth_review or bandwidth_review["hours"] != 720:
                item["risk"].append("missing30")
            elif bandwidth_review["peak"] >= item["bandwidth"] * 0.8 and "bandwidth" not in item["risk"]:
                item["risk"].append("bandwidth")
    req = DescribeInstanceAttributeRequest()
    req.set_InstanceId(iid)
    latest = json.loads(client.do_action_with_exception(req))["Instances"]["DBInstanceAttribute"][0]
    req = DescribeIntranetAttributeRequest()
    req.set_InstanceId(iid)
    latest_net = json.loads(client.do_action_with_exception(req))
    if (
        any(
            latest.get(k) != x.get(k)
            for k in (
                *expected,
                "InstanceClass",
                "Connections",
                "Capacity",
                "ZoneId",
                "Bandwidth",
                "EngineVersion",
                "HasRenewChangeOrder",
            )
        )
        or int(latest_net["IntranetBandwidth"]) != bandwidth
    ):
        return dict(reason="changed")
    return dict(
        windows=windows,
        through=str(through),
        assessment=assessment,
        recommended=recommend(choices),
        connections=x["Connections"],
        maintenance=[x.get("MaintainStartTime"), x.get("MaintainEndTime")],
        bandwidth_review=bandwidth_review,
        sku=x["InstanceClass"],
        memory=x["Capacity"],
        zone=x["ZoneId"],
        base=base,
        bandwidth=network["IntranetBandwidth"],
        standard=x["Bandwidth"],
        choices=choices,
        checked=datetime.now(TZ).isoformat(),
    )
