"""Reconcile signed daily changes by charge type and instance."""

from collections import defaultdict
from decimal import Decimal

ZERO = Decimal(0)
FIELDS = ("product_name", "region", "instance_id", "subscription_type")


def classify(row):
    if row["item"] == "Refund":
        return "refund"
    if row["item"] == "SubscriptionOrder":
        return "order" if row["amount"] >= 0 else "adjustment"
    if row["item"] == "PayAsYouGoBill" and row["amount"] >= 0:
        return "usage"
    return "adjustment"


def explain(lines, today, kind):
    if kind != "usage":
        return {"cause": kind}
    current = [r for r in lines if r["stamp"] == today]
    previous = [r for r in lines if r["stamp"] != today]
    if not previous:
        return {"cause": "first_seen"}
    if not current:
        return {"cause": "absent"}
    # An aggregate bill without item and meter cannot identify a unit-price change.
    keys = {(r["billing_item"], r["unit"], r["code"], r["spec"]) for r in lines}
    if (len(keys) != 1 or not lines[0]["billing_item"] or not lines[0]["unit"]
            or not lines[0]["code"] or (lines[0]["code"] == "ecs" and lines[0]["spec"] in (None, "", "null"))
            or any(r["qty"] is None or r["qty"] <= 0 for r in lines)):
        return {"cause": "usage_unknown"}
    before = sum(r["qty"] for r in previous)
    after = sum(r["qty"] for r in current)
    old_rate = sum(r["amount"] for r in previous) / before
    new_rate = sum(r["amount"] for r in current) / after
    volume = (after - before / 7) * old_rate
    rate = (new_rate - old_rate) * after
    return dict(cause="volume" if abs(volume) >= abs(rate) else "rate",
                volume_delta=volume, rate_delta=rate, unit=lines[0]["unit"],
                prior_qty=before / 7, qty=after, prior_rate=old_rate, rate=new_rate,
                meter=lines[0]["billing_item"])


def breakdown(lines, target):
    today = str(target)
    groups = defaultdict(list)
    components = defaultdict(lambda: [ZERO, ZERO])
    for line in lines:
        key = tuple(line[k] for k in FIELDS)
        groups[key, classify(line)].append(line)
        components[line["subscription_type"]][int(line["stamp"] != today)] += line["amount"]

    changes = []
    totals = defaultdict(lambda: [ZERO, ZERO, 0])
    for (key, kind), group in groups.items():
        current = [r for r in group if r["stamp"] == today]
        previous = [r for r in group if r["stamp"] != today]
        amount = sum((r["amount"] for r in current), ZERO)
        prior = sum((r["amount"] for r in previous), ZERO)
        delta = (amount * 7 - prior) / 7
        totals[kind][0] += amount
        totals[kind][1] += prior
        totals[kind][2] += len(current)
        if not delta:
            continue
        terms = sorted({str(r["period"]) + r["period_unit"] for r in current
                        if r.get("period") and r.get("period_unit")}) if kind == "order" else []
        changes.append(dict(zip(FIELDS, key), kind=kind, amount=amount, baseline=prior / 7,
                            delta=delta, prior_days=len({r["stamp"] for r in previous}),
                            charges=len(current), terms=terms, product_code=current[0]["code"] if current else None,
                            **explain(group, today, kind)))
    changes.sort(key=lambda x: -abs(x["delta"]))
    summary = [dict(kind=k, amount=a, baseline=b/7, delta=(a*7-b)/7, charges=n)
               for k, (a, b, n) in totals.items()]
    summary.sort(key=lambda x: -abs(x["delta"]))
    return dict(components=[dict(subscription_type=k, amount=a, baseline=b/7)
                            for k, (a, b) in components.items()],
                causes=summary, changes=changes,
                drivers=[r for r in changes if r["delta"] >= Decimal("0.01")][:10])


def load_breakdown(db, key, start, target):
    lines = db.query(
        """SELECT billing_date stamp,product_name,region,instance_id,subscription_type,item,
        pretax_amount amount, billing_item, pricing_unit unit, product_code code,
        `usage` qty, service_period period, service_period_unit period_unit,
        JSON_UNQUOTE(JSON_EXTRACT(raw_data,'$.InstanceSpec')) spec
        FROM bill_items WHERE account_id=%s AND currency='CNY' AND billing_date BETWEEN %s AND %s
        ORDER BY billing_date,id""", (key, str(start), str(target)))
    return breakdown(lines, target)
