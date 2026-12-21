from datetime import date

from fastapi import HTTPException
from cloudlens.core.billing.analysis import DAY, analyze, total
from cloudlens.core.services import resource_review as review
from web.backend.services.verified_costs import snapshot, period_rows


def assets(rows, valid):
    for r in rows:
        p = r["product_code"]
        iid = r["instance_id"]
        if not iid or p not in ("kvstore", "rds", "slb", "eip", "cdt"):
            continue
        if p == "cdt":
            if not iid.startswith("eip-"):
                continue
            p = "eip"
        if p in ("kvstore", "eip"):
            iid = iid.split(";")[0]
        if not iid or date.fromisoformat(r["billing_date"]) not in valid:
            continue
        r["asset"] = (p, iid)
        yield r


def resources(rows, valid, end):
    selected = list(assets(rows, valid))
    regions = {r["asset"]: r.get("region") for r in selected}
    start = end - 29 * DAY
    report = analyze(selected, valid, start, end, "asset", start - 30 * DAY)
    return [
        dict(product=r["name"][0], instance=r["name"][1], region=regions[r["name"]], cost=float(round(r["accrued"], 2)))
        for r in report["rows"]
        if r["accrued"] > 0
    ]


def refresh(config):
    snap = snapshot(config, True)
    if not snap:
        raise HTTPException(422, "仅支持阿里云")
    db, key, today, valid, quality = snap
    end = quality["latest"]
    if not end or not 1 <= (today - end).days <= 2 or total(valid, end - 29 * DAY, end) is None:
        raise HTTPException(422, "需连续 30 天已核对账单")
    rows = period_rows(db, key, config, end - 29 * DAY, end)
    return review.scan(config, resources(rows, valid, end), end)


def accrued_difference(rows, valid, executed, start, end):
    """Use a full pre-action week and omit the transition day."""
    from cloudlens.core.services.savings_verification import money

    first = executed - 7 * DAY
    start = max(start, executed + DAY)
    n = (end - start).days + 1
    if n < 7:
        return {"reason": "waiting"}
    if total(valid, first, end) is None:
        return {"reason": "unverified"}
    if not rows or len({r["asset"] for r in rows}) != 1:
        return {"reason": "missing"}
    if any(r["pretax_amount"] < 0 and r["billing_date"] >= str(first) for r in rows):
        return {"reason": "adjustment"}
    report = analyze(rows, valid, first, end, "day", first - (end - first) - DAY)
    values = {date.fromisoformat(r["name"]): r["accrued"] for r in report["rows"]}
    if report["estimated"] or any(values.get(first + i * DAY, 0) <= 0 for i in range((end - first).days + 1) if i != 7):
        return {"reason": "coverage"}
    baseline = money(sum(values[first + i * DAY] for i in range(7)) * n / 7)
    actual = money(sum(values[start + i * DAY] for i in range(n)))
    return dict(
        mode="accrued",
        prior=first,
        start=start,
        end=end,
        records=n,
        baseline=baseline,
        actual=actual,
        net=baseline - actual,
    )


def review_evidence(config, task, month):
    from dateutil.relativedelta import relativedelta

    snap = snapshot(config, True)
    if not snap or not task["executed"]:
        return {"reason": "manual"}
    db, scope, now, valid, quality = snap
    start = date.fromisoformat(month + "-01")
    end = min(now - DAY, start + relativedelta(months=1) - DAY)
    first = task["executed"] - 7 * DAY
    if db.query_one(
        """SELECT id FROM savings_tasks WHERE scope=%s AND instance=%s
        AND executed BETWEEN %s AND %s AND id<>%s LIMIT 1""",
        (scope, task["instance"], first, end, task["id"]),
    ):
        return {"reason": "overlap"}
    rows = period_rows(db, scope, config, first, end)
    selected = [r for r in assets(rows, valid) if r["asset"][1] == task["instance"]]
    return accrued_difference(selected, valid, task["executed"], start, end)
