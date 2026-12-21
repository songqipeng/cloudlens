"""Shared reconciled CNY basis for accounts with daily synchronization enabled."""

from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal

from fastapi import HTTPException
from cloudlens.core.bill_sync import TZ, ensure_schedule
from cloudlens.core.database import DatabaseFactory
from cloudlens.core.billing.analysis import analyze, comparison, reconcile, DIMENSIONS, DAY


def snapshot(config, required=False):
    if config.provider != "aliyun":
        return None
    db = DatabaseFactory.create_adapter("mysql")
    key = f"{config.access_key_id[:10]}-{config.name}"
    ensure_schedule(db)
    schedule = db.query_one(
        "SELECT enabled,last_error,last_success FROM bill_sync_schedule WHERE account_id=%s", (key,)
    )
    if not required and not (schedule and schedule["enabled"]):
        return None
    now = datetime.now(TZ).date()
    valid, quality = reconcile(db, key, now)
    quality["schedule"] = schedule
    return db, key, now, valid, quality


def overview(snap, include_outlook=False):
    db, key, now, valid, quality = snap
    report = {**comparison(valid, now), "quality": quality}
    if not include_outlook:
        return report
    from cloudlens.core.billing.usage_outlook import outlook

    end = quality["latest"]
    usage = {}
    if end and 1 <= (now - end).days <= 2:
        # Match drivers.classify: negative corrections are adjustments.
        rows = db.query(
            """SELECT billing_date stamp, SUM(pretax_amount) net,
            SUM(CASE WHEN item='PayAsYouGoBill' AND pretax_amount>=0
                     THEN pretax_amount ELSE 0 END) metered
            FROM bill_items WHERE account_id=%s AND currency='CNY'
            AND billing_date BETWEEN %s AND %s GROUP BY billing_date""",
            (key, str(end - DAY * 27), str(end)),
        )
        for row in rows:
            stamp = date.fromisoformat(str(row["stamp"]))
            if valid.get(stamp) == row["net"]:
                usage[stamp] = row["metered"]
    result = outlook(now, valid, usage)
    return {**report, "outlook": result, "forecast": result["forecast"] if result else None}


def breakdown(snap):
    db, key, now, valid, _ = snap
    if comparison(valid, now)["current_month"] is None:
        return None
    rows = db.query(
        """SELECT product_code code,MAX(product_name) name,SUM(pretax_amount) amount FROM bill_items
        WHERE account_id=%s AND currency='CNY' AND billing_date>=%s AND billing_date<%s
        GROUP BY product_code ORDER BY amount DESC""",
        (key, str(now.replace(day=1)), str(now)),
    )
    return {
        "categories": rows,
        "total": sum(row["amount"] for row in rows),
        "source": "verified",
        "by_type": {row["code"]: row["amount"] for row in rows},
        "billing_cycle": str(now)[:7],
    }


def trend(snap, days, start_date, end_date, granularity):
    db, key, now, valid, _ = snap
    end = min(now - DAY, date.fromisoformat(end_date)) if end_date else now - DAY
    start = (
        date.fromisoformat(start_date) if start_date else (end - DAY * (days - 1) if days else min(valid, default=end))
    )
    monthly = granularity == "monthly"
    amounts = defaultdict(Decimal)
    for stamp, value in sorted(valid.items()):
        if start <= stamp <= end:
            amounts[str(stamp)[:7] if monthly else str(stamp)] += value
    parts = defaultdict(lambda: defaultdict(Decimal))
    if amounts:
        for row in db.query(
            """SELECT billing_date,product_code,SUM(pretax_amount) amount
            FROM bill_items WHERE account_id=%s AND currency='CNY' AND billing_date BETWEEN %s AND %s
            GROUP BY billing_date,product_code""",
            (key, str(start), str(end)),
        ):
            stamp = row["billing_date"]
            if date.fromisoformat(stamp) in valid:
                parts[stamp[:7] if monthly else stamp][row["product_code"] or "other"] += row["amount"]
    points = [{"date": d, "total_cost": n, "breakdown": dict(parts[d])} for d, n in amounts.items()]
    values = list(amounts.values())
    label = "monthly" if monthly else "daily"
    change = 100 * (values[-1] / values[0] - 1) if values and values[0] > 0 else None
    missing = max(0, (end - start).days + 1 - sum(start <= d <= end for d in valid))
    summary = {
        "through": end,
        "missing_days": missing,
        "total_cost": sum(values) if values else None,
        f"avg_{label}_cost": sum(values) / len(values) if values else None,
        f"min_{label}_cost": min(values, default=None),
        f"max_{label}_cost": max(values, default=None),
        "trend_pct": change,
        "trend": "N/A" if change is None else "上升" if change > 0 else "下降" if change < 0 else "平稳",
    }
    return {
        "success": True,
        "chart_data": points,
        "summary": summary,
        "source": "verified",
        "start_date": start,
        "end_date": end,
        "snapshots_count": len(points),
        "granularity": granularity,
    }


def period_rows(db, key, config, prior, end):
    from cloudlens.core.billing.renewal_cause import attach_periods

    rows = db.query(
        """SELECT item,product_code,billing_date,subscription_type,service_period,service_period_unit,
        product_name,region,instance_id,resource_group,cost_unit,tag,pretax_amount,
        CAST(JSON_UNQUOTE(JSON_EXTRACT(raw_data,'$.PretaxGrossAmount')) AS DECIMAL(23,12)) gross,
        CAST(JSON_UNQUOTE(JSON_EXTRACT(raw_data,'$.InvoiceDiscount')) AS DECIMAL(23,12)) discount,
        CAST(JSON_UNQUOTE(JSON_EXTRACT(raw_data,'$.PretaxAmount')) AS DECIMAL(23,12)) original,
        CAST(JSON_UNQUOTE(JSON_EXTRACT(raw_data,'$.PaymentAmount')) AS DECIMAL(23,12)) paid
        FROM bill_items WHERE account_id=%s AND currency='CNY' AND billing_date<=%s
        AND (billing_date>=%s OR subscription_type='Subscription')""",
        (key, str(end), str(prior)),
    )
    attach_periods(rows, config, db, key)
    from cloudlens.core.billing.finance import attach_gaap, attach_purchases, read
    attach_gaap(rows, read(db, key, date(2000,1,1), "gaap"))
    attach_purchases(db,key,rows)
    return rows


def management(snap, config):
    from dateutil.relativedelta import relativedelta

    db, key, now, valid, quality = snap
    end = quality["latest"]
    start = now.replace(day=1)
    if not end or end < start or (now-end).days > 2:
        return None
    prior = start - relativedelta(months=1)
    rows = period_rows(db, key, config, prior, end)
    result = analyze(rows, valid, start, end, "month", prior)
    if result["gaps"] or result["charged"] != sum(v for d,v in valid.items() if start <= d <= end):
        return None
    payments = defaultdict(Decimal)
    for row in rows:
        day = date.fromisoformat(row["billing_date"])
        if start <= day <= end and row.get("payment_time"):
            payments[str(day)] += row["pretax_amount"]
    previous = None if result["previous_gaps"] or result["prior_end"] >= start else result["base_accrued"]
    return dict(through=end, accrued=result["accrued"], previous=previous, booked=result["charged"],
                carried=result["carried"], discount=result["accrued_discount"], estimated=result["estimated"],
                confirmed=result["confirmed"], unknown=result["unknown"], payments=dict(sorted(payments.items())),
                paid=result["source"]["paid"])


def explore(config, start, end, prior, dimension, search):
    snap = snapshot(config, True)
    if not snap:
        raise HTTPException(422, "仅支持已同步的阿里云账单")
    db, key, now, valid, quality = snap
    end = end or now - DAY
    start = start or end.replace(day=1)
    if not start <= end < now or (end - start).days >= 366 or start.year < 2000:
        raise HTTPException(422, "请选择已结束的账单日，最多 366 天")
    prior = prior or start - (end - start) - DAY
    if dimension not in DIMENSIONS or min(start, prior).year < 2000 or prior >= start or prior + (end - start) >= start:
        raise HTTPException(422, "请使用两个不重叠的已结束区间，每期最多 366 天")
    rows = period_rows(db, key, config, prior, end)
    from cloudlens.core.billing.ownership import read_rules

    rules = read_rules(db, key) if dimension in ("project", "department") else ()
    data = analyze(rows, valid, start, end, dimension, prior, search, rules)
    data["quality"] = quality
    if data["source"]["original"] is not None:
        data["source"]["difference"] = data["charged"] - data["source"]["original"]
    data["reference"] = (
        sum((v for d, v in valid.items() if start <= d <= end), Decimal(0)) if not search.strip() else None
    )
    return data
