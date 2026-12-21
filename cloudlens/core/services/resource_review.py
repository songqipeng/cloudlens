"""Read-only checks for paid workloads. Absent observations never count as inactivity."""

import json
from collections import defaultdict
from datetime import datetime, timedelta
from math import isfinite
from hashlib import sha256

from cloudlens.core.bill_sync import TZ

HOURS = 168
RULES = {
    "rds": ("acs_rds_dashboard", ("CpuUsage", "MemoryUsage", "ConnectionUsage", "IOPSUsage", "DiskUsage")),
    "kvstore": (
        "acs_kvstore",
        ("CpuUsage", "MemoryUsage", "ConnectionUsage", "IntranetInRatio", "IntranetOutRatio", "UsedQPS","IntranetIn","IntranetOut"),
    ),
    "slb": (
        "acs_slb_dashboard",
        ("InstanceNewConnection", "InstanceActiveConnection", "InstanceTrafficRX", "InstanceTrafficTX"),
    ),
    "eip": ("acs_vpc_eip", ("net_rx.rate", "net_tx.rate")),
    "oss": ("acs_oss_dashboard", ("TotalRequestCount",)),
}


def scope(config):
    return "review8v1_" + sha256(config.access_key_id.encode()).hexdigest()[:20]


def observation(points, end_ms, percent=False):
    bins = {}
    for point in points:
        try:
            offset = end_ms - int(point["timestamp"])
            if offset < 0 or offset >= HOURS * 3600000 or offset % 3600000:
                continue
            avg = float(point.get("Average", point.get("Value")))
            peak = float(point.get("Maximum", point.get("Value")))
            if not (isfinite(avg) and isfinite(peak) and 0 <= avg <= peak) or (percent and peak > 100):
                continue
            if offset in bins and bins[offset] != (avg, peak):
                return {"hours": 0}
            bins[offset] = (avg, peak)
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
    if not bins:
        return {"hours": 0}
    return dict(
        hours=len(bins), avg=sum(v[0] for v in bins.values()) / len(bins), peak=max(v[1] for v in bins.values())
    )


def classify(product, metrics):
    if any(metrics.get(k, {}).get("hours") != HOURS for k in RULES[product][1]):
        return "missing"
    if product in ("rds", "kvstore"):
        limits = {"CpuUsage": 30, "MemoryUsage": 60, "ConnectionUsage": 20, "IOPSUsage": 20, "DiskUsage": 80}
        if metrics["CpuUsage"]["avg"] < 10 and all(v["peak"] < limits[k] for k, v in metrics.items() if k in limits):
            if product == "kvstore" and (
                metrics["UsedQPS"]["peak"] > 0
                or max(metrics["IntranetInRatio"]["peak"], metrics["IntranetOutRatio"]["peak"]) >= 20
            ):
                return "throughput"
            return "low"
        return "active"
    return "quiet" if all(v["peak"] == 0 for v in metrics.values()) else "active"


def sample(cms, product, ids, end):
    namespace, names = RULES[product]
    key = "BucketName" if product == "oss" else "instanceId"
    result = {iid: {} for iid in ids}
    for offset in range(0, len(ids), 4):
        group = ids[offset : offset + 4]
        dims = json.dumps([{key: iid} for iid in group])
        for name in names:
            points = cms.get_metric_statistics(namespace, name, dims, end - timedelta(days=7), end)
            by_id = defaultdict(list)
            for p in points or []:
                by_id[p.get(key)].append(p)
            for iid in group:
                result[iid][name] = observation(
                    by_id[iid], int(end.timestamp() * 1000), product in ("rds", "kvstore") and name.endswith("Usage")
                )
    return result


def inventory(config):
    import oss2

    auth = oss2.Auth(config.access_key_id, config.access_key_secret)
    service = oss2.Service(auth, "https://oss-cn-hangzhou.aliyuncs.com", connect_timeout=8)
    return [(b.name, b.location.removeprefix("oss-")) for b in oss2.BucketIterator(service)]


def scan(config, resources, through):
    from cloudlens.core.monitor import CloudMonitor
    from cloudlens.core.cache import CacheManager

    end = datetime.combine(through + timedelta(days=1), datetime.min.time(), TZ)
    cms = CloudMonitor(config)
    issues = []
    try:
        for iid, region in inventory(config):
            resources.append(dict(product="oss", instance=iid, region=region, cost=None))
    except Exception:
        issues.append("oss")
    for product in RULES:
        selected = [r for r in resources if r["product"] == product]
        ids = sorted({r["instance"] for r in selected})
        samples = sample(cms, product, ids, end)
        for row in selected:
            metrics = samples[row["instance"]]
            row.update(metrics=metrics, state=classify(product, metrics))
    resources.sort(
        key=lambda r: (
            {"throughput": 0, "quiet": 0, "low": 1, "missing": 2, "active": 3}[r["state"]],
            -(r["cost"] or 0),
        )
    )
    result = dict(checked=datetime.now(TZ).isoformat(), through=str(through), items=resources, issues=issues)
    CacheManager(ttl_seconds=36 * 3600).set(scope(config), config.name, result)
    return result
