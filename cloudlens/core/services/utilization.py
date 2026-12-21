"""A per-account ECS scan snapshot. Missing observations are never zero-filled."""

from datetime import datetime, timezone
from hashlib import sha256
from math import isfinite

IO_METRICS = {
    "net_in_pct": "IntranetInRateUtilization",
    "net_out_pct": "IntranetOutRateUtilization",
    "read_pct": "DiskReadIOPSUtilization",
    "write_pct": "DiskWriteIOPSUtilization",
}
LOAD_KEYS = ("cpu", "memory", *IO_METRICS)
PEAK_LIMIT = 80


def incomplete(metrics, days):
    for key in LOAD_KEYS:
        avg = metric(metrics.get("avg_" + key), 100)
        peak = metric(metrics.get("max_" + key), 100)
        if (
            avg is None
            or peak is None
            or peak < avg
            or metrics.get(key + "_samples") != 24 * days
            or metrics.get(key + "_status", "complete") != "complete"
        ):
            return True
    return False


def cache_type(config):
    identity = f"{config.provider}:{config.access_key_id}"
    return "ecs_util_" + sha256(identity.encode()).hexdigest()[:20]


def metric(value, limit=None):
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    if not isfinite(n) or n < 0 or (limit is not None and n > limit):
        return None
    return round(n, 3)


def observations(metrics):
    values = {}
    for key in LOAD_KEYS:
        avg = metric(metrics.get("avg_" + key), 100)
        peak = metric(metrics.get("max_" + key), 100)
        values["avg_" + key] = avg
        values["max_" + key] = peak if peak is not None and (avg is None or peak >= avg) else None
        values[key + "_samples"] = metrics.get(key + "_samples")
    for key in (
        *LOAD_KEYS,
        "internet_in",
        "internet_out",
        "intranet_in",
        "intranet_out",
        "disk_read_iops",
        "disk_write_iops",
    ):
        if key + "_status" in metrics:
            for field in (key + "_status", key + "_samples", "p95_" + key, "avg_" + key, "max_" + key):
                if field not in values:
                    values[field] = metrics.get(field)
    rates = [
        metric(metrics.get(k))
        for k in ("avg_intranet_in", "avg_intranet_out", "avg_internet_in", "avg_internet_out", "avg_network_bps")
    ]
    values["avg_network_bps"] = max((x for x in rates if x is not None), default=None)
    return values


def save_scan(cache, config, account, days, rows, failed_regions, skipped):
    cache.set(
        resource_type=cache_type(config),
        account_name=account,
        data={
            "checked": datetime.now(timezone.utc).isoformat(),
            "days": days,
            "items": rows,
            "failed_regions": sorted(set(failed_regions)),
            "skipped": skipped,
        },
    )


def high_peak(metrics):
    return any((metric(metrics.get("max_" + key), 100) or 0) >= PEAK_LIMIT for key in LOAD_KEYS)


def eligible_plan(row):
    plan = row.get("sizing") or {}
    days = plan.get("days")
    metrics = row.get("metrics") or {}
    return (
        bool(plan.get("target"))
        and row.get("charge_type") == "PostPaid"
        and isinstance(days, int)
        and days >= 7
        and not high_peak(metrics)
        and not incomplete(metrics, days)
        and all(
            0 <= plan.get(key, PEAK_LIMIT) < PEAK_LIMIT for key in ("projected_cpu", "projected_memory", "projected_io")
        )
    )


def size_candidates(rows, days):
    """Compare observed same-zone shapes, keeping all projected peaks below 80%."""

    for row in rows:
        row.pop("sizing", None)
        if not row["idle"] or row["status"] != "Running":
            continue
        m = row["metrics"]
        plan = row["sizing"] = {"reason": "metrics", "days": days}
        if high_peak(m):
            plan["reason"] = "peak"
            continue
        if days < 7 or incomplete(m, days):
            continue
        cpu, ram = row.get("cpu"), row.get("memory")
        if not cpu or not ram or not row.get("zone") or not (row.get("spec") or "").startswith("ecs."):
            plan["reason"] = "shape"
            continue
        cpu_load, ram_load = cpu * m["max_cpu"], ram * m["max_memory"]
        plan.update(min_cpu=int(cpu_load // 80) + 1, min_memory=int(ram_load // 80) + 1)
        plan["reason"] = "capacity" if plan["min_cpu"] >= cpu and plan["min_memory"] >= ram else "no_peer"
        family = row["spec"].rsplit(".", 1)[0]
        peers = [
            p
            for p in rows
            if p.get("zone") == row["zone"]
            and p["region"] == row["region"]
            and (p.get("spec") or "").rsplit(".", 1)[0] == family
            and p["spec"] != row["spec"]
            and p.get("cpu")
            and p.get("memory")
            and cpu_load / 80 < p["cpu"] <= cpu
            and ram_load / 80 < p["memory"] <= ram
            and (p["cpu"] < cpu or p["memory"] < ram)
            and p.get("charge_type") == row.get("charge_type")
        ]

        # A conservative screening scenario, not a published SKU guarantee.
        def io_projection(peer):
            factor = max(cpu / peer["cpu"], ram / peer["memory"])
            return max(m["max_" + k] for k in IO_METRICS) * factor

        if peers:
            peers = [p for p in peers if io_projection(p) < PEAK_LIMIT]
            if not peers:
                plan["reason"] = "io_capacity"
                continue
            peer = min(peers, key=lambda p: (p["cpu"], p["memory"], p["spec"]))
            plan.update(
                reason="candidate",
                projected_io=round(io_projection(peer), 2),
                target=peer["spec"],
                cpu=peer["cpu"],
                memory=peer["memory"],
                projected_cpu=round(cpu_load / peer["cpu"], 2),
                projected_memory=round(ram_load / peer["memory"], 2),
                peers=[p["instance_id"] for p in peers if p["spec"] == peer["spec"]],
            )
