"""Read-only bill evidence for monthly ECS savings confirmation."""

import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


def shape(row):
    cfg = row.get("cfg") or ""
    spec = row.get("spec") or ""
    exact = re.search(r"实例规格[:：]\s*(ecs\.[\w.-]+)", cfg)
    family = re.search(r"实例规格族[:：]\s*(ecs\.[\w-]+)", cfg)
    if spec in ("null", "-"):
        spec = ""
    if exact and spec and exact[1] != spec:
        return None
    spec = spec or (exact[1] if exact else "")
    if not re.fullmatch(r"ecs\.[\w-]+\.[\w-]+", spec):
        return None
    if family and family[1] != spec.rsplit(".", 1)[0]:
        return None
    return spec


def amount(row):
    try:
        n = Decimal(str(row["amount"]))
        return n if n.is_finite() and n >= 0 else None
    except InvalidOperation:
        return None


def full_day(row):
    required = {"秒": 86400, "Second": 86400, "小时": 24, "Hour": 24}
    return (row["item"] == "PayAsYouGoBill" and row["mode"] == "PayAsYouGo"
            and row["unit"] in required and str(row["period"]) == str(required[row["unit"]]))


def single_month(row):
    return (row["item"] == "SubscriptionOrder" and row["mode"] == "Subscription"
            and row["unit"] in ("月", "Month") and str(row["period"]) == "1")


def money(value):
    return value.quantize(Decimal(".01"), rounding=ROUND_HALF_UP)


def verify(rows, executed, start, end, verified):
    """Compare whole orders or full-day usage only. No automatic ledger writes."""
    start = max(executed, start)
    if start > end:
        return {"reason": "waiting"}
    rows = sorted((r for r in rows if r["day"] <= end), key=lambda r: r["day"])
    prior = [r for r in rows if r["day"] < executed]
    later = [r for r in rows if start <= r["day"] <= end]
    result = dict(start=start, end=end, records=len(later))
    if not prior or not later:
        return dict(result, reason="missing")
    before, after = prior[-1], later[0]
    result.update(old_spec=shape(before), new_spec=shape(after), prior=before["day"])
    if any(r["item"] == "Refund" or amount(r) is None for r in later):
        return dict(result, reason="adjustment")
    if after["mode"] == "Subscription":
        if len(later) != 1 or sum(r["day"] == before["day"] for r in prior) != 1:
            return dict(result, reason="mixed")
        if not single_month(before) or not single_month(after):
            return dict(result, reason="term")
        if (executed - before["day"]).days > 45:
            return dict(result, reason="stale")
        base = [before]
        mode = "subscription"
        result["order_day"] = after["day"]
    else:
        start = max(start, executed + timedelta(days=1))
        result["start"] = start
        days = (end - start).days + 1
        if days < 7:
            return dict(result, reason="waiting")
        first = executed - timedelta(days=7)
        base = [r for r in prior if r["day"] >= first]
        later = [r for r in later if r["day"] >= start]
        result.update(records=len(later), prior=first)
        if (len(base) != 7 or len(later) != days
                or len({r["day"] for r in base + later}) != 7 + days):
            return dict(result, reason="coverage")
        if not all(full_day(r) for r in base + later):
            return dict(result, reason="hours")
        mode = "daily"
    selected = base + later
    if any(r["currency"] != "CNY" or amount(r) is None or r["billing_item"] for r in selected):
        return dict(result, reason="adjustment")
    if not before["region"] or any(r["region"] != before["region"] for r in selected):
        return dict(result, reason="region")
    if (any(not shape(r) for r in selected) or len({shape(r) for r in base}) != 1
            or len({shape(r) for r in later}) != 1):
        return dict(result, reason="shape")
    # A missing sync day can conceal another order, refund or configuration change.
    if any(result["prior"] + timedelta(days=i) not in verified
           for i in range((end - result["prior"]).days + 1)):
        return dict(result, reason="unverified")
    between = [r for r in rows if executed < r["day"] < start]
    if any(shape(r) != shape(later[0]) or r["region"] != before["region"]
           or r["mode"] != after["mode"] or r["item"] == "Refund" for r in between):
        return dict(result, reason="intermediate")
    baseline = money(sum(amount(r) for r in base) * len(later) / len(base))
    actual = money(sum(amount(r) for r in later))
    result.update(mode=mode, baseline=baseline, actual=actual, net=baseline-actual,
                  new_spec=shape(later[0]), region=before["region"])
    return result


def bill_evidence(db, scope, task, month, now):
    executed = task["executed"]
    if not executed or not task["instance"]:
        return {"reason": "manual"}
    start = date.fromisoformat(month + "-01")
    next_month = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    last = min(next_month, now) - timedelta(days=1)
    first = executed - timedelta(days=45)
    if last < max(start, executed):
        return {"reason": "waiting"}
    params = (scope, task["instance"], str(first), str(last))
    overlap = db.query_one("""SELECT id FROM savings_tasks WHERE scope=%s AND instance=%s
        AND executed BETWEEN %s AND %s AND id<>%s LIMIT 1""", (*params, task["id"]))
    if overlap:
        return {"reason": "overlap"}
    rows = db.query("""SELECT billing_date AS day, region, item, billing_item, currency,
        subscription_type AS mode, service_period AS period, service_period_unit AS unit,
        pretax_amount AS amount, instance_config AS cfg,
        JSON_UNQUOTE(JSON_EXTRACT(raw_data,'$.InstanceSpec')) AS spec
        FROM bill_items WHERE account_id=%s AND instance_id=%s AND billing_date BETWEEN %s AND %s
        AND product_code='ecs'""", params)
    for row in rows:
        row["day"] = date.fromisoformat(str(row["day"]))
    verified = db.query("""SELECT day FROM bill_sync_days WHERE account_id=%s
        AND day BETWEEN %s AND %s AND verified=1""", (scope, str(first), str(last)))
    return verify(rows, executed, start, last, {date.fromisoformat(str(r["day"])) for r in verified})
