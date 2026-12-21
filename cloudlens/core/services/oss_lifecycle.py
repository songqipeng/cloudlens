"""Read-only bucket evidence. Never enumerate objects or read their contents."""

import re
from datetime import datetime, timedelta

from cloudlens.core.bill_sync import TZ
from cloudlens.core.services.metric_series import collect


def bucket_evidence(bucket):
    from oss2.exceptions import NoSuchLifecycle

    size = count = rules = None
    try:
        stat = bucket.get_bucket_stat()
        size, count = stat.standard_storage, stat.standard_object_count
    except Exception:
        pass
    try:
        rules = [
            dict(
                expires=getattr(rule.expiration, "days", None),
                transitions=[
                    dict(tier=t.storage_class, days=t.days, access=bool(t.is_access_time))
                    for t in rule.storage_transitions or []
                ],
            )
            for rule in bucket.get_bucket_lifecycle().rules
            if rule.status == "Enabled"
        ]
    except NoSuchLifecycle:
        rules = []
    except Exception:
        pass
    return dict(standard_bytes=size, objects=count, rules=rules)


def inspect_bucket(config, asset, through):
    import oss2

    from cloudlens.core.cache import CacheManager
    from cloudlens.core.monitor import CloudMonitor

    region, name = asset["region"], asset["instance"]
    if not re.fullmatch(r"[a-z0-9-]+", region):
        raise ValueError("Invalid OSS region")
    auth = oss2.Auth(config.access_key_id, config.access_key_secret)
    bucket = oss2.Bucket(auth, f"https://oss-{region}.aliyuncs.com", name, connect_timeout=8)
    report = bucket_evidence(bucket)
    end = datetime.combine(through + timedelta(days=1), datetime.min.time(), TZ)
    cache = CacheManager(ttl_seconds=100 * 86400)
    client = CloudMonitor(config).client
    windows = {
        n: collect(
            client,
            cache,
            config.name,
            config.access_key_id,
            region,
            "acs_oss_dashboard",
            "GetObjectCount",
            "BucketName",
            name,
            end,
            n,
        )
        for n in (90, 30, 7)
    }
    return dict(**report, windows=windows, through=str(through))
