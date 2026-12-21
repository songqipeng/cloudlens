"""Read-only CLB capacity envelope; no assumed SKU or rate card."""

from datetime import datetime, timedelta
from math import ceil

from cloudlens.core.bill_sync import TZ
from cloudlens.core.services.metric_series import collect
from cloudlens.core.services.resource_review import RULES


def assess(windows):
    keys = RULES["slb"][1]
    rows = [windows.get(n, {}).get(k, {}) for n in (7, 30, 90) for k in keys]
    if any(r.get("status") != "complete" or r.get("peak") is None or r.get("p95") is None for r in rows):
        return dict(state="missing")
    peaks = [max(windows[n][k]["peak"] for n in windows) for k in keys]
    if not any(peaks):
        return dict(state="quiet")
    # Conservative screening policy, not provider SKU limits.
    limits = [10, 100, 1e6, 1e6]
    if any(v >= limit for v, limit in zip(peaks, limits)):
        return dict(state="active")
    return dict(state="low", minimum=[max(1, ceil(v * 2)) for v in peaks])


def review(config, asset, through):
    from cloudlens.core.cache import CacheManager
    from cloudlens.core.monitor import CloudMonitor

    end = datetime.combine(through + timedelta(days=1), datetime.min.time(), TZ)
    client = CloudMonitor(config).client
    cache = CacheManager(ttl_seconds=100 * 86400)
    namespace, keys = RULES["slb"]
    windows = {
        n: {
            k: collect(
                client,
                cache,
                config.name,
                config.access_key_id,
                asset["region"],
                namespace,
                k,
                "instanceId",
                asset["instance"],
                end,
                n,
            )
            for k in keys
        }
        for n in (90, 30, 7)
    }
    return dict(windows=windows, **assess(windows))
