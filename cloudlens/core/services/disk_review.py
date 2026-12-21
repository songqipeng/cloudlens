"""Aliyun cloud disk evidence. Filesystem occupancy is per device, never inferred from I/O."""

import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from cloudlens.core.services.metric_series import HOUR, fetch, hourly, number, summary


def attachment(disk):
    host = disk.get("InstanceId")
    mounts = (disk.get("MountInstances") or {}).get("MountInstance") or []
    if disk.get("Status") == "Available" and not host and not mounts and disk.get("Type") == "data":
        return "detached"
    if disk.get("Status") == "In_use" and host and all(m.get("InstanceId") == host for m in mounts):
        return "attached"
    return "verify"


def describe(disk, region):
    return dict(
        id=disk["DiskId"],
        region=region,
        size=disk["Size"],
        category=disk["Category"],
        kind=disk.get("Type"),
        charge=disk.get("DiskChargeType"),
        state=attachment(disk),
        detached=disk.get("DetachedTime") or None,
        host=disk.get("InstanceId") or None,
        level=disk.get("PerformanceLevel") or None,
        iops=number(disk.get("IOPS")) or None,
        throughput=number(disk.get("Throughput")) or None,
    )


def stamp(value):
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return int(dt.timestamp() * 1000) if dt.tzinfo else None
    except ValueError:
        return None


def filesystems(disk, rows, start, end):
    """Require the current attachment, an exact serial match and a stable device."""
    host = disk.get("InstanceId")
    attached = stamp(disk.get("AttachedTime"))
    if not attached or attachment(disk) != "attached":
        return []
    groups = defaultdict(list)
    for row in rows:
        serial = row.get("id_serial")
        if not serial or serial not in (disk["DiskId"], disk["DiskId"].removeprefix("d-")):
            continue
        device = row.get("device")
        if isinstance(device, str) and device and row.get("instanceId") == host:
            groups[device].append(row)
    result = []
    for device, series in sorted(groups.items()):
        points = hourly(series, "instanceId", host, max(start, attached + HOUR - 1), end)
        points = {t: v for t, v in points.items() if v[1] <= 100}
        if points:
            result.append(
                dict(
                    device=device,
                    latest=points.get(end, (None, None))[0],
                    **summary(points, (end - start) // HOUR, "ok"),
                )
            )
    return result


def performance(disk, rows, start, end):
    series = {}
    conflicts = set()
    for row in rows:
        ts = stamp(row.get("TimeStamp"))
        if row.get("DiskId") != disk["DiskId"] or not ts or not start < ts <= end or ts % HOUR:
            continue
        values = number(row.get("IOPSTotal")), number(row.get("BPSTotal"))
        if ts in series and series[ts] != values:
            conflicts.add(ts)
        series[ts] = values
    results = {}
    for i, (key, field, unit) in enumerate([("iops", "IOPS", 1), ("throughput", "Throughput", 1024**2)]):
        points = {t: (v[i] / unit, v[i] / unit) for t, v in series.items() if t not in conflicts and v[i] is not None}
        limit = number(disk.get(field))
        stat = summary(points, (end - start) // HOUR, "ok")
        stat["load"] = 100 * stat["peak"] / limit if limit and points else None
        results[key] = stat
    return results


def assess(config, region, disk, days):
    from aliyunsdkcore.client import AcsClient
    from aliyunsdkecs.request.v20140526.DescribeDiskMonitorDataRequest import DescribeDiskMonitorDataRequest

    from cloudlens.core.monitor import CloudMonitor

    if days not in (7, 30, 90) or attachment(disk) != "attached":
        raise ValueError("Unsupported disk window")
    client = AcsClient(config.access_key_id, config.access_key_secret, region)
    end = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
    start = end - timedelta(days=days)
    lo, hi = int(start.timestamp() * 1000), int(end.timestamp() * 1000)
    dims = json.dumps([{"instanceId": disk["InstanceId"]}])
    rows, state = fetch(
        CloudMonitor(config).client, "acs_ecs_dashboard", "diskusage_utilization", dims, start, end, 3600
    )
    fs = filesystems(disk, rows, lo, hi)
    if state == "ok" and not fs:
        state = "unmatched"
    samples = []
    io_error = False
    for n in range(0, days, 7):
        req = DescribeDiskMonitorDataRequest()
        req.set_DiskId(disk["DiskId"])
        req.set_Period(3600)
        req.set_StartTime(max(start, end - timedelta(days=n + 7)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        req.set_EndTime((end - timedelta(days=n)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        try:
            response = json.loads(client.do_action_with_exception(req))
            samples.extend(response["MonitorData"]["DiskMonitorData"])
        except Exception:
            io_error = True
            break
    io = performance(disk, samples, lo, hi)
    risks = [k for k, v in io.items() if (v["load"] or 0) >= 80]
    if any(f["peak"] >= 80 for f in fs):
        risks.append("capacity")
    incomplete = (
        io_error
        or not fs
        or any(f["status"] != "complete" for f in fs)
        or any(s["status"] != "complete" or s["load"] is None for s in io.values())
    )
    return dict(
        days=days,
        through=end.isoformat(),
        filesystems=fs,
        filesystem_status=state,
        io=io,
        io_error=io_error,
        risks=risks,
        incomplete=incomplete,
    )
