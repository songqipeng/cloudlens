"""Read-only, paginated Aliyun subscription and resource-package inventory."""

import json
from datetime import datetime
from .renewal_cause import TZ, local_time


def inventory(client, source):
    from aliyunsdkbssopenapi.request.v20171214.QueryAvailableInstancesRequest import QueryAvailableInstancesRequest
    from aliyunsdkbssopenapi.request.v20171214.QueryResourcePackageInstancesRequest import (
        QueryResourcePackageInstancesRequest,
    )

    items = []
    total = None
    page = 1
    while total is None or len(items) < total:
        req = QueryAvailableInstancesRequest() if source == "subscription" else QueryResourcePackageInstancesRequest()
        if source == "subscription":
            req.set_SubscriptionType("Subscription")
        req.set_PageSize(100)
        req.set_PageNum(page)
        data = json.loads(client.do_action_with_exception(req))["Data"]
        count = int(data["TotalCount"])
        if int(data["PageNum"]) != page or count < 0 or total not in (None, count):
            raise ValueError("Inventory changed while paging")
        total = count
        batch = data["InstanceList"] if source == "subscription" else data["Instances"]["Instance"]
        if not isinstance(batch, list) or (not batch and total) or len(items) + len(batch) > total:
            raise ValueError("Incomplete inventory")
        items.extend(batch)
        page += 1
    rows = {}
    for item in items:
        stamp = item.get("EndTime") or item.get("ExpiryTime") or item.get("ExpireTime")
        iid = item.get("InstanceID") or item.get("InstanceId")
        product = item.get("ProductCode") or item.get("ResourcePackageName")
        if not (stamp and iid and product):
            continue
        day = str(local_time(stamp).date())
        rows[product, iid, day] = dict(product=product, instance=iid, day=day, renew=item.get("RenewStatus"))
    return dict(
        rows=list(rows.values()), unknown=len(items) - len(rows), checked=datetime.now(TZ).isoformat(timespec="seconds")
    )


def ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS finance_expiry (
        scope VARCHAR(100),source VARCHAR(32),payload JSON NOT NULL,
        PRIMARY KEY(scope,source)) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin""")


def refresh(db, key, config):
    from cloudlens.core.bill_fetcher import BillFetcher
    import logging

    ensure(db)
    client = BillFetcher(config.access_key_id, config.access_key_secret).client
    failed = []
    for source in ("subscription", "package"):
        try:
            data = inventory(client, source)
            db.execute(
                """INSERT INTO finance_expiry VALUES(%s,%s,%s)
                         ON DUPLICATE KEY UPDATE payload=VALUES(payload)""",
                (key, source, json.dumps(data)),
            )
        except Exception as exc:
            logging.warning("Expiry refresh deferred: %s %s", source, type(exc).__name__)
            failed.append(source)
    return failed


def merge(db, key, dates, today, end):
    ensure(db)
    status = []
    aliases = {"emapreduce": "emr", "aidbs": "hdm", "cms": "grafana", "mpapi": "mpapi-mt9-dt57"}

    def identity_for(r):
        code = r["product"].lower()
        return aliases.get(code, code), r["instance"]

    rows = {}
    for row in sorted(dates, key=lambda r: (bool(r.get("source")), r["day"])):
        rows[identity_for(row)] = [row]
    for entry in db.query("SELECT source,payload FROM finance_expiry WHERE scope=%s", (key,)):
        data = entry["payload"]
        if isinstance(data, str):
            data = json.loads(data)
        label = "云端订阅" if entry["source"] == "subscription" else "云端资源包"
        age = (today - local_time(data["checked"]).date()).days
        stale = not 0 <= age <= 1
        status.append(
            dict(name=label, checked=data["checked"], stale=stale, unknown=data["unknown"], count=len(data["rows"]))
        )
        found = {}
        for r in data["rows"]:
            identity = identity_for(r)
            found.setdefault(identity, [])
            if str(today) <= r["day"] <= str(end):
                found[identity].append(dict(**r, source=label + ("（旧快照）" if stale else "")))
        for k, values in found.items():
            if not stale or k not in rows:
                rows[k] = values
    return [r for values in rows.values() for r in values], status
