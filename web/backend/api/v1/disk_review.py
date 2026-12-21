"""Read-only disk inventory, capacity evidence and detached disk costs."""

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query

from cloudlens.core.bill_sync import TZ
from cloudlens.core.services.disk_review import assess, attachment, describe
from web.backend.api.dependencies import get_account
from web.backend.services.verified_costs import snapshot

router = APIRouter(prefix="/api/optimization")


def inventory(config, region, disk_id=None):
    from aliyunsdkcore.client import AcsClient
    from aliyunsdkecs.request.v20140526.DescribeDisksRequest import DescribeDisksRequest

    client = AcsClient(config.access_key_id, config.access_key_secret, region)
    disks = {}
    page = 1
    total = None
    while True:
        req = DescribeDisksRequest()
        req.set_accept_format("json")
        req.set_PageSize(100)
        req.set_PageNumber(page)
        if disk_id:
            req.set_DiskIds(json.dumps([disk_id]))
        req.set_connect_timeout(4)
        req.set_read_timeout(10)
        result = json.loads(client.do_action_with_exception(req))
        if total is None:
            total = result["TotalCount"]
        batch = result["Disks"]["Disk"]
        previous = len(disks)
        disks.update({d["DiskId"]: d for d in batch})
        if total != result["TotalCount"] or len(disks) > total or (len(disks) == previous and total):
            raise ValueError("Inconsistent disk inventory")
        if len(disks) == total:
            break
        page += 1
    return list(disks.values())


def regional_inventory(config, region):
    return [describe(d, region) for d in inventory(config, region)]


def regions_for(config):
    from cloudlens.core.services.analysis_service import AnalysisService

    if config.provider != "aliyun":
        raise HTTPException(422, "Only Aliyun accounts are supported")
    try:
        return sorted(
            set(AnalysisService._get_all_regions(config.access_key_id, config.access_key_secret, strict=True))
        )
    except Exception as exc:
        raise HTTPException(502, "Region discovery failed") from exc


@router.get("/disk-capacity-batch")
def batch(account: str, region: str, disks: str):
    config = get_account(account)
    ids = set(disks.split(","))
    if not all(ids) or len(ids) > 50 or region not in regions_for(config):
        raise HTTPException(422, "Invalid disk selection")

    def attached():
        return {d["DiskId"]: d for d in inventory(config, region) if d["DiskId"] in ids and attachment(d) == "attached"}

    before = attached()
    result = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {key: pool.submit(assess, config, region, d, 7) for key, d in before.items()}
        for key, job in jobs.items():
            try:
                result[key] = job.result()
            except Exception:
                logging.getLogger(__name__).warning("Disk metrics unavailable")
    after = attached()
    stable = {
        k: v
        for k, v in result.items()
        if k in after
        and describe(before[k], region) == describe(after[k], region)
        and before[k].get("AttachedTime") == after[k].get("AttachedTime")
    }
    return {"success": True, "data": stable}


@router.get("/disk-capacity")
def capacity(account: str, region: str, disk: str, days: int = 7):
    config = get_account(account)
    if days not in (7, 30, 90) or not disk or region not in regions_for(config):
        raise HTTPException(422, "Invalid disk query")

    def read():
        rows = inventory(config, region, disk)
        if len(rows) != 1 or rows[0]["DiskId"] != disk:
            raise HTTPException(404, "Disk not found")
        return rows[0]

    current = read()
    if attachment(current) != "attached":
        raise HTTPException(409, "Refresh disk inventory")
    report = assess(config, region, current, days)
    latest = read()
    if describe(latest, region) != describe(current, region) or latest.get("AttachedTime") != current.get(
        "AttachedTime"
    ):
        raise HTTPException(409, "Disk changed during review")
    return {"success": True, "data": report}


def summarize(disks, bills, valid, today):
    start = today.replace(day=1)
    yesterday = today - timedelta(days=1)
    if start == today:
        start = yesterday.replace(day=1)
    dates = {start + timedelta(days=i) for i in range((today - start).days)}
    missing = sorted(dates - set(valid))
    by_id = {}
    for bill in bills:
        by_id.setdefault(bill["instance_id"], {})[str(bill["billing_date"])] = bill["amount"]
    for disk in disks:
        daily = by_id.get(disk["id"], {})
        disk["amount"] = sum(daily.values(), Decimal(0)) if daily and not missing else None
        disk["yesterday"] = daily.get(str(yesterday)) if yesterday in valid else None
        disk["days"] = len(daily)
    disks.sort(key=lambda d: (d["amount"] is None, -(d["amount"] or 0), d["id"]))
    return dict(items=disks, start=start, end=yesterday, missing=missing)


@router.get("/unattached-disks")
def review(account: str = Query(..., min_length=1), region: str = Query(..., min_length=1)):
    config = get_account(account)
    regions = regions_for(config)
    if region != "all" and region not in regions:
        raise HTTPException(422, "Unknown region")
    selected = regions if region == "all" else [region]
    if not selected:
        raise HTTPException(502, "No regions discovered")
    disks = []
    failed = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        jobs = {r: pool.submit(regional_inventory, config, r) for r in selected}
        for name, job in jobs.items():
            try:
                disks.extend(job.result())
            except Exception:
                failed.append(name)
    inventory_rows = disks
    disks = [d.copy() for d in inventory_rows if d.get("state") == "detached" and d.get("charge") == "PostPaid"]
    billing_error = False
    try:
        db, key, today, valid, _ = snapshot(config, True)
        start = (today - timedelta(days=1)).replace(day=1)
        bills = (
            db.query(
                """SELECT instance_id,billing_date,SUM(pretax_amount) amount
            FROM bill_items WHERE account_id=%s AND currency='CNY' AND product_code='yundisk'
            AND subscription_type='PayAsYouGo' AND billing_date>=%s AND billing_date<%s
            GROUP BY instance_id,billing_date""",
                (key, str(start), str(today)),
            )
            if disks
            else []
        )
    except Exception:
        logging.getLogger(__name__).warning("Disk billing snapshot unavailable", exc_info=True)
        today, valid, bills = datetime.now(TZ).date(), set(), []
        billing_error = True
    return {
        "success": True,
        "data": dict(
            **summarize(disks, bills, valid, today),
            inventory=inventory_rows,
            billing_error=billing_error,
            regions=regions,
            checked=len(selected) - len(failed),
            failed=failed,
            as_of=datetime.now(TZ),
        ),
    }
