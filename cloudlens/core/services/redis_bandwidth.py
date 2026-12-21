"""Reconcile Redis metered bandwidth and stress-test lower limits. No mutations."""

import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from math import isfinite

from cloudlens.core.bill_sync import TZ

DAY = timedelta(days=1)
HOUR = 3600000


def daily_lines(client, stamp, iid):
    from aliyunsdkbssopenapi.request.v20171214.QueryInstanceBillRequest import QueryInstanceBillRequest

    lines = []
    total = None
    count = 0
    for page in range(1, 101):
        req = QueryInstanceBillRequest()
        req.set_BillingCycle(stamp[:7])
        req.set_BillingDate(stamp)
        req.set_ProductCode("kvstore")
        req.set_Granularity("DAILY")
        req.set_SubscriptionType("PayAsYouGo")
        req.set_IsBillingItem(True)
        req.set_PageSize(100)
        req.set_PageNum(page)
        result = json.loads(client.do_action_with_exception(req), parse_float=Decimal)
        if not result.get("Success"):
            raise ValueError("billing request rejected")
        data = result["Data"]
        if total is not None and total != int(data["TotalCount"]):
            raise ValueError("billing page count changed")
        total = int(data["TotalCount"])
        batch = data["Items"]["Item"]
        count += len(batch)
        for r in batch:
            if r["InstanceID"].split(";")[0] != iid:
                continue
            if (
                r["BillingDate"] != stamp
                or r["ProductCode"] != "kvstore"
                or r["Currency"] != "CNY"
                or r["Item"] not in ("PayAsYouGoBill", "WipeZero")
                or r["SubscriptionType"] != "PayAsYouGo"
            ):
                raise ValueError("unexpected billing basis")
            if r["Item"] == "WipeZero":
                continue
            lines.append({k: str(r.get(k, "")) for k in ("BillingItem", "Usage", "UsageUnit", "PretaxAmount")})
        if count == total:
            return lines
        if not batch or count > total:
            break
    raise ValueError("incomplete billing pages")


def reconcile(lines, totals, extra):
    """Require all 30 full days and stable measured price before extrapolating."""
    rates = set()
    amount = Decimal(0)
    matched = 0
    for day, expected in totals.items():
        items = lines.get(day, [])
        if not items or sum(Decimal(x["PretaxAmount"]) for x in items) != expected:
            continue
        parts = [x for x in items if x["BillingItem"] == "带宽包秒级计费" and x["UsageUnit"] == "MB/小时"]
        if not parts:
            continue
        cost = sum(Decimal(x["PretaxAmount"]) for x in parts)
        units = sum(Decimal(x["Usage"]) for x in parts)
        if units <= 0 or cost < 0:
            continue
        matched += 1
        amount += cost
        if units == extra * 24:
            rates.add(cost / units)
        else:
            rates.add(None)
    full = matched == len(totals) == 30
    rate = next(iter(rates)) if full and len(rates) == 1 else None
    return dict(matched=matched, amount=amount if full else None, rate=rate)


def billing(config, iid, through, extra):
    from cloudlens.core.bill_fetcher import BillFetcher
    from cloudlens.core.cache import CacheManager
    from cloudlens.core.database import DatabaseFactory
    from cloudlens.core.billing.analysis import reconcile as verified_days

    db = DatabaseFactory.create_adapter("mysql")
    scope = f"{config.access_key_id[:10]}-{config.name}"
    valid, _ = verified_days(db, scope, datetime.now(TZ).date())
    totals = {
        r["billing_date"]: r["amount"]
        for r in db.query(
            """SELECT billing_date,SUM(pretax_amount) amount FROM bill_items WHERE account_id=%s
        AND currency='CNY' AND product_code='kvstore' AND item='PayAsYouGoBill'
        AND SUBSTRING_INDEX(instance_id,';',1)=%s AND billing_date BETWEEN %s AND %s GROUP BY billing_date""",
            (scope, iid, str(through - 29 * DAY), str(through)),
        )
        if date.fromisoformat(r["billing_date"]) in valid
    }
    client = BillFetcher(config.access_key_id, config.access_key_secret).client
    cache = CacheManager(ttl_seconds=86400)
    identity = sha256((config.access_key_id + "|" + iid).encode()).hexdigest()[:20]
    lines = {}
    for stamp in totals:
        key = f"redis_bw_{identity}_{stamp}"
        items = cache.get(key, config.name)
        if items is None:
            items = daily_lines(client, stamp, iid)
            if items:
                cache.set(key, config.name, items)
        lines[stamp] = items
    result = reconcile(lines, totals, extra)
    if result["matched"] == 30:
        result["adjustment"] = db.query_one(
            """SELECT COALESCE(SUM(pretax_amount),0) amount FROM bill_items
            WHERE account_id=%s AND currency='CNY' AND product_code='kvstore' AND item='WipeZero'
            AND SUBSTRING_INDEX(instance_id,';',1)=%s AND billing_date BETWEEN %s AND %s""",
            (scope, iid, str(through - 29 * DAY), str(through)),
        )["amount"]
    return result


def hourly(points, iid, end_ms):
    series = {}
    for point in points:
        if point.get("instanceId") != iid:
            continue
        stamp = int(point["timestamp"])
        delta = end_ms - stamp
        if not 0 <= delta < 720 * HOUR or delta % HOUR:
            continue
        value = float(point["Maximum"]) / 1048576
        if isfinite(value) and value >= 0:
            series[stamp] = max(value, series.get(stamp, 0))
    return series


def scenarios(incoming, outgoing, standard, current, rate):
    peaks = {s: max(incoming[s], outgoing[s]) for s in incoming.keys() & outgoing.keys()}
    if len(peaks) != 720:
        return dict(hours=len(peaks), options=[])
    stamp = max(peaks, key=peaks.get)
    peak = peaks[stamp]
    options = []
    targets = sorted({current, standard, *range((standard // 25 + 1) * 25, current, 25)}, reverse=True)
    for cap in targets:
        cost = rate * 720 * (cap - standard) if rate is not None else None
        diff = rate * 720 * (current - cap) if rate is not None else None
        options.append(
            dict(
                cap=cap,
                cost=cost,
                difference=diff,
                load=100 * peak / cap,
                exceeded=sum(v >= cap for v in peaks.values()),
                high=sum(v >= 0.8 * cap for v in peaks.values()),
            )
        )
    return dict(
        hours=len(peaks),
        peak=peak,
        peak_end=datetime.fromtimestamp(stamp / 1000, TZ).isoformat(),
        direction="out" if outgoing[stamp] >= incoming[stamp] else "in",
        p95=sorted(peaks.values())[683],
        options=options,
    )


def assess(config, iid, through, standard, current):
    from cloudlens.core.monitor import CloudMonitor

    if not 0 < standard < current <= 10000:
        return None
    result = dict(through=str(through), matched=0, amount=None, rate=None, hours=0, options=[])
    try:
        result.update(billing(config, iid, through, current - standard))
    except Exception:
        result["billing_error"] = True
    try:
        end = datetime.combine(through + DAY, datetime.min.time(), TZ)
        cms = CloudMonitor(config)
        values = []
        for name in ("IntranetIn", "IntranetOut"):
            points = []
            for n in (0, 10, 20):
                points.extend(
                    cms.get_metric_statistics(
                        "acs_kvstore", name, json.dumps([{"instanceId": iid}]), end - (n + 10) * DAY, end - n * DAY
                    )
                )
            values.append(hourly(points, iid, int(end.timestamp() * 1000)))
        result.update(scenarios(*values, standard, current, result["rate"]))
    except Exception:
        result["monitor_error"] = True
    return result
