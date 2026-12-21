"""Read-only ECS renewal feasibility and same-zone compute price comparisons."""

import json
from datetime import datetime, timedelta
from decimal import Decimal
from math import isfinite

from cloudlens.core.bill_sync import TZ
from cloudlens.core.services.utilization import IO_METRICS, PEAK_LIMIT

METRICS = {
    "cpu": "CPUUtilization",
    "ram": "memory_usedutilization",
    "rx": "IntranetInRate",
    "tx": "IntranetOutRate",
    "read": "DiskReadIOPS",
    "write": "DiskWriteIOPS",
    **IO_METRICS,
}


def peak(points, iid, end_ms, percent):
    samples = {}
    for p in points:
        if p.get("instanceId") != iid:
            continue
        try:
            offset = end_ms - int(p["timestamp"])
            value = float(p["Maximum"])
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
        if not 0 <= offset < 720 * 3600000 or offset % 3600000:
            continue
        if not isfinite(value) or value < 0 or (percent and value > 100):
            continue
        samples[offset] = max(samples.get(offset, 0), value)
    return dict(hours=len(samples), peak=max(samples.values()) if len(samples) == 720 else None)


def available(response, zone):
    result = set()
    for z in response["AvailableZones"]["AvailableZone"]:
        if z["ZoneId"] != zone or z["Status"] != "Available":
            continue
        for group in z["AvailableResources"]["AvailableResource"]:
            if group["Type"] != "InstanceType":
                continue
            for item in group["SupportedResources"]["SupportedResource"]:
                if item.get("Status") == "Available" and item.get("StatusCategory") == "WithStock":
                    result.add(item["Value"])
    return result


def options(current, types, stock):
    family = current["spec"].rsplit(".", 1)[0]
    result = {}
    for item in types:
        sku = item["InstanceTypeId"]
        if sku not in stock or sku == current["spec"] or sku.rsplit(".", 1)[0] != family:
            continue
        cpu = int(item["CpuCoreCount"])
        ram = int(float(item["MemorySize"]) * 1024)
        if not (0 < cpu <= current["cpu"] and 0 < ram <= current["memory"]):
            continue
        if cpu == current["cpu"] and ram == current["memory"]:
            continue
        result[sku] = dict(
            sku=sku, cpu=cpu, ram=ram, rx=item.get("InstanceBandwidthRx"), tx=item.get("InstanceBandwidthTx")
        )
    return sorted(result.values(), key=lambda r: (-r["cpu"], -r["ram"], r["sku"]))


def compute_price(response, sku):
    price = response["PriceInfo"]["Price"]
    if price["Currency"] != "CNY":
        return None
    lines = [r for r in price["DetailInfos"]["DetailInfo"] if r["Resource"] == "instanceType"]
    if len(lines) != 1:
        return None
    attrs = lines[0]["Attributes"]["Attribute"]
    if [v["Value"] for v in attrs if v["Code"] == "InstanceType"] != [sku]:
        return None
    amount = Decimal(str(lines[0]["TradePrice"]))
    return amount if amount.is_finite() and amount > 0 else None


def quote(client, zone, sku):
    from aliyunsdkecs.request.v20140526.DescribePriceRequest import DescribePriceRequest

    req = DescribePriceRequest()
    req.set_InstanceType(sku)
    req.set_ZoneId(zone)
    req.set_ResourceType("instance")
    req.set_InstanceNetworkType("vpc")
    req.set_PriceUnit("Month")
    req.set_Period(1)
    req.set_IoOptimized("optimized")
    # Required in zones that do not offer the default disk. Exclude its line.
    req.set_SystemDiskCategory("cloud_essd")
    req.set_SystemDiskSize(40)
    req.set_SystemDiskPerformanceLevel("PL1")
    try:
        return compute_price(json.loads(client.do_action_with_exception(req)), sku)
    except Exception:
        return None


def evaluate(current, target, stats, base, price):
    ratios = {}
    risks = []
    limits = {
        "cpu": (current["cpu"], target["cpu"]),
        "ram": (current["memory"], target["ram"]),
        "rx": (1, (target["rx"] or 0) * 1000),
        "tx": (1, (target["tx"] or 0) * 1000),
    }
    # Stress case for I/O where the SKU response omits guaranteed disk IOPS.
    factor = max(current["cpu"] / target["cpu"], current["memory"] / target["ram"])
    limits.update({k: (factor, 1) for k in IO_METRICS})
    for name, (scale, limit) in limits.items():
        value = stats.get(name, {}).get("peak")
        if value is None or limit <= 0:
            risks.append("missing")
            continue
        ratio = value * scale / limit * (100 if name in ("rx", "tx") else 1)
        ratios[name] = ratio
        if ratio >= PEAK_LIMIT:
            risks.append(name)
    if any(stats[k]["peak"] is None for k in ("read", "write")):
        risks.append("missing")
    diff = base - price if base is not None and price is not None else None
    if diff is None or diff <= 0:
        risks.append("price")
    return dict(
        **target,
        ratios=ratios,
        risks=list(dict.fromkeys(risks)),
        price=price,
        monthly=diff,
        annual=diff * 12 if diff is not None else None,
    )


def compare(config, current):
    from aliyunsdkcore.client import AcsClient
    from aliyunsdkecs.request.v20140526.DescribeInstancesRequest import DescribeInstancesRequest
    from aliyunsdkecs.request.v20140526.DescribeInstanceTypesRequest import DescribeInstanceTypesRequest
    from aliyunsdkecs.request.v20140526.DescribeResourcesModificationRequest import DescribeResourcesModificationRequest

    from cloudlens.core.monitor import CloudMonitor

    iid = current["instance_id"]
    zone = current["zone"]
    sku = current["spec"]
    client = AcsClient(config.access_key_id, config.access_key_secret, current["region"])

    def query(req):
        return json.loads(client.do_action_with_exception(req))

    req = DescribeInstancesRequest()
    req.set_InstanceIds(json.dumps([iid]))
    instances = query(req)["Instances"]["Instance"]
    expected = dict(
        InstanceId=iid,
        InstanceType=sku,
        ZoneId=zone,
        Status="Running",
        InstanceChargeType="PrePaid",
        InstanceNetworkType="vpc",
        Cpu=current["cpu"],
        Memory=current["memory"],
        OSType="linux",
    )
    if len(instances) != 1 or any(instances[0].get(k) != v for k, v in expected.items()):
        return dict(reason="scope")
    req = DescribeResourcesModificationRequest()
    req.set_ResourceId(iid)
    req.set_DestinationResource("InstanceType")
    req.set_OperationType("RenewDowngrade")
    req.set_ZoneId(zone)
    stock = available(query(req), zone)
    req = DescribeInstanceTypesRequest()
    req.set_InstanceTypeFamily(sku.rsplit(".", 1)[0])
    choices = options(current, query(req)["InstanceTypes"]["InstanceType"], stock)
    now = datetime.now(TZ)
    end = now.replace(hour=0, minute=0, second=0, microsecond=0)
    cms = CloudMonitor(config)
    stats = {}
    for key, name in METRICS.items():
        points = cms.get_metric_statistics(
            "acs_ecs_dashboard", name, json.dumps([{"instanceId": iid}]), end - timedelta(days=30), end
        )
        stats[key] = peak(points, iid, int(end.timestamp() * 1000), key in ("cpu", "ram", *IO_METRICS))
    base = quote(client, zone, sku)
    rows = [evaluate(current, t, stats, base, quote(client, zone, t["sku"])) for t in choices]
    rows.sort(key=lambda r: (bool(r["risks"]), -(r["monthly"] or 0)))
    return dict(
        checked=now.isoformat(), through=str(end.date() - timedelta(days=1)), base=base, stats=stats, choices=rows
    )
