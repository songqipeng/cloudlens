"""Regional snapshot review. No destructive API calls."""

import json
from collections import Counter
from datetime import datetime, timezone

from cloudlens.core.services.disk_review import stamp


def pages(client, request, kind):
    rows = {}
    total = None
    for page in range(1, 501):
        req = request()
        req.set_PageSize(100)
        req.set_PageNumber(page)
        data = json.loads(client.do_action_with_exception(req))
        if total is None:
            total = int(data["TotalCount"])
        batch = data[kind + "s"][kind]
        if total != int(data["TotalCount"]) or data["PageNumber"] != page:
            break
        for item in batch:
            key = item[kind + "Id"]
            if key in rows:
                raise ValueError("Duplicate inventory page")
            rows[key] = item
        if len(rows) == total:
            return rows
        if not batch:
            break
    raise ValueError("Partial inventory")


def classify(snapshots, disks, now, keep, days):
    counts = Counter()
    result = []
    for item in sorted(snapshots, key=lambda s: stamp(s.get("CreationTime")) or 0, reverse=True):
        disk = item.get("SourceDiskId")
        created = stamp(item.get("CreationTime"))
        age = (now - created) // 86400000 if created else None
        expiry = stamp(item.get("RetentionEndTime") or item.get("ExpireTime"))
        expired = expiry <= now if expiry else None
        orphan = bool(disk and disk not in disks) if disks is not None and disk else None
        complete = item.get("Status") == "accomplished"
        if complete and created and age >= 0:
            counts[disk] += 1
        protected = (
            not complete
            or orphan is None
            or age is None
            or age < days
            or counts[disk] <= keep
            or item.get("Usage") != "none"
            or item.get("Tags", {}).get("Tag")
            or item.get("SourceSnapshotId")
            or item.get("SnapshotGroupId")
            or item.get("ProductCode")
            or (expiry and not expired)
        )
        result.append(
            dict(
                id=item["SnapshotId"],
                disk=disk,
                age=age,
                expired=expired,
                orphan=orphan,
                overdue=age is not None and age >= days,
                protected=bool(protected),
            )
        )
    return result


def scan(config, region, keep, days):
    from aliyunsdkcore.client import AcsClient
    from aliyunsdkecs.request.v20140526.DescribeDisksRequest import DescribeDisksRequest
    from aliyunsdkecs.request.v20140526.DescribeSnapshotsRequest import DescribeSnapshotsRequest

    client = AcsClient(config.access_key_id, config.access_key_secret, region)
    snapshots = pages(client, DescribeSnapshotsRequest, "Snapshot")
    try:
        disks = pages(client, DescribeDisksRequest, "Disk")
    except Exception:
        disks = None
    return classify(snapshots.values(), disks, int(datetime.now(timezone.utc).timestamp() * 1000), keep, days)
