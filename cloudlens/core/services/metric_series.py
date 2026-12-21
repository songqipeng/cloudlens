"""CMS hourly observations. Timestamps denote the end of a completed hour."""

import json
import logging
from datetime import timedelta
from math import ceil, isfinite

from aliyunsdkcore.request import CommonRequest

logger = logging.getLogger(__name__)
HOUR = 3600000


def failure(code):
    code = str(code).lower()
    if code.startswith(("403", "forbidden", "nopermission", "accessdenied", "unauthorized")):
        return "permission_denied"
    if code in {"metricnotfound", "invalidmetricname.notfound", "unsupportedmetric", "metricnotexist"}:
        return "unsupported"
    return "request_failed"


def fetch(client, namespace, name, dimensions, start, end, period):
    """Return all pages or discard incomplete responses. Bound request sizes."""
    if period <= 0 or start >= end:
        raise ValueError("Invalid monitoring window")
    rows = []
    while start < end:
        stop = min(end, start + timedelta(seconds=period * 168))
        params = dict(
            Namespace=namespace,
            MetricName=name,
            Dimensions=dimensions,
            StartTime=int(start.timestamp() * 1000),
            EndTime=int(stop.timestamp() * 1000),
            Period=str(period),
        )
        seen = set()
        while True:
            request = CommonRequest()
            request.set_domain("metrics.aliyuncs.com")
            request.set_version("2019-01-01")
            request.set_action_name("DescribeMetricList")
            request.set_protocol_type("https")
            for k, v in params.items():
                request.add_query_param(k, v)
            try:
                data = json.loads(client.do_action_with_exception(request))
                if str(data.get("Success", True)).lower() != "true" or str(data.get("Code", "200")) not in (
                    "200",
                    "Success",
                    "OK",
                ):
                    return [], failure(data.get("Code"))
                points = data["Datapoints"]
                if isinstance(points, str):
                    points = json.loads(points)
                if not isinstance(points, list) or not all(isinstance(p, dict) for p in points):
                    return [], "request_failed"
                rows.extend(points)
                token = data.get("NextToken")
                if not token:
                    break
                if token in seen or len(seen) >= 100:
                    return [], "request_failed"
                seen.add(token)
                params["NextToken"] = token
            except Exception as exc:
                return [], failure(getattr(exc, "get_error_code", lambda: "")())
        start = stop
    return rows, "ok" if rows else "no_samples"


def number(value):
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if isfinite(n) and n >= 0 and not isinstance(value, bool) else None


def hourly(rows, dimension, iid, start, end):
    points = {}
    conflicts = set()
    for row in rows:
        if row.get(dimension) != iid:
            continue
        try:
            ts = int(row["timestamp"])
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
        if not start < ts <= end or ts % HOUR:
            continue
        avg = number(row.get("Average", row.get("Value")))
        peak = number(row.get("Maximum", row.get("Value")))
        if avg is None or peak is None or peak < avg:
            continue
        if ts in points and points[ts] != (avg, peak):
            conflicts.add(ts)
        points[ts] = avg, peak
    for ts in conflicts:
        del points[ts]
    return points


def summary(points, expected, status):
    values = sorted(avg for avg, peak in points.values())
    count = len(values)
    if status in ("ok", "no_samples"):
        status = "complete" if count == expected else ("partial" if count else "no_samples")
    return dict(
        status=status,
        samples=count,
        expected=expected,
        avg=sum(values) / count if count else None,
        peak=max((peak for avg, peak in points.values()), default=None),
        p95=values[ceil(count * 0.95) - 1] if count else None,
    )


def collect(client, cache, account, scope, region, namespace, name, dimension, iid, end, days):
    """Merge only missing weekly blocks into a rolling, account-scoped history."""
    from hashlib import sha256

    if not 1 <= days <= 90 or end.minute or end.second or end.microsecond or end.tzinfo is None:
        raise ValueError("Expected 1-90 days ending at a timezone-aware whole hour")
    identity = json.dumps([scope, region, namespace, name, dimension, iid])
    key = "cms_hour_" + sha256(identity.encode()).hexdigest()[:40]
    hi = int(end.timestamp() * 1000)
    lo = hi - days * 24 * HOUR
    try:
        saved = cache.get(key, account, region) if cache else None
    except Exception:
        logger.warning("CMS history read failed for %s, using live samples", name)
        cache = saved = None
    history = {ts: (avg, peak) for ts, avg, peak in saved or []}
    dims = json.dumps([{dimension: iid}])
    state = "ok"
    added = 0
    for offset in range(0, days, 7):
        right = end - timedelta(days=offset)
        left = end - timedelta(days=min(days, offset + 7))
        a, b = int(left.timestamp() * 1000), int(right.timestamp() * 1000)
        missing = [t for t in range(a + HOUR, b + 1, HOUR) if t not in history]
        if not missing:
            continue
        start = left + timedelta(milliseconds=missing[0] - a - HOUR)
        stop = left + timedelta(milliseconds=missing[-1] - a)
        rows, status = fetch(client, namespace, name, dims, start, stop, 3600)
        if status not in ("ok", "no_samples"):
            state = status
            break
        points = hourly(rows, dimension, iid, a, b)
        for ts in missing:
            if ts in points:
                if (
                    name
                    in {
                        "CPUUtilization",
                        "DiskReadIOPSUtilization",
                        "DiskWriteIOPSUtilization",
                        "IntranetInRateUtilization",
                        "IntranetOutRateUtilization",
                        "memory_usedutilization",
                        "CpuUsage",
                        "MemoryUsage",
                        "DiskUsage",
                        "IOPSUsage",
                        "ConnectionUsage",
                    }
                    and points[ts][1] > 100
                ):
                    continue
                history[ts] = points[ts]
                added += 1
    if added and cache:
        cutoff = max(history) - 90 * 24 * HOUR
        try:
            cache.set(key, account, [[ts, *history[ts]] for ts in sorted(history) if ts > cutoff], region)
        except Exception:
            logger.warning("CMS history write failed for %s", name)
    selected = {ts: v for ts, v in history.items() if lo < ts <= hi}
    return summary(selected, days * 24, state)
