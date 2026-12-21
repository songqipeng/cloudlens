"""Read-only ECS expiry and subscription order comparisons."""

import re
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from cloudlens.core.bill_sync import TZ


def months(order):
    multiplier = {"月": 1, "Month": 1, "年": 12, "Year": 12}.get(order["unit"])
    try:
        value = Decimal(str(order["period"]))
        if multiplier and value.is_finite() and 0 < value <= 120 and value == int(value):
            return int(value) * multiplier
    except InvalidOperation:
        pass
    return None


def compare(order, instance, contracts, target="实例"):
    """Compare isolated compute or disk charges against unambiguous candidate terms."""
    spec = instance["spec"]
    rules = None
    day = str(order["day"])
    for contract in contracts:
        candidate = contract.get("rules") or {}
        start = str(contract.get("effective_from") or "")
        end = str(contract.get("effective_to") or "")
        if start and max(start, str(candidate.get("pricing_from") or "")) <= day <= end:
            rules = candidate
            break
    if rules is None:
        return {"check": "outside"}
    if not rules.get("price_terms"):
        return {"check": "no_terms"}
    if order["code"] != "vm" or not spec or not same_shape(order, instance):
        return {"check": "scope"}
    term = months(order)
    rates = set()
    for t in rules["price_terms"]:
        if (t.get("code") != "vm" or t.get("target") != target
                or ((target == "实例" or t.get("families")) and spec.rsplit(".", 1)[0] not in (t.get("families") or []))):
            continue
        duration = t.get("duration", "")
        if duration != "不限时长" and not any(
            term == int(n) * (12 if u == "年" else 1)
            for n, u in re.findall(r"(\d+)(个月|年)", duration)
        ):
            continue
        rate = t.get("payable")
        if isinstance(rate, (float, int)) and 0 < rate <= 1:
            rates.add(rate)
    if len(rates) != 1:
        return {"check": "scope"}
    rate = rates.pop()
    result = {"candidate_rate": rate, "check": "mixed"}
    if order["billing_item"] == target or (target == "实例" and order["billing_item"] in ("实例规格", "实例计算费", "InstanceType")):
        result["check"] = "unknown"
        if order["gross"] is not None and order["gross"] > 0:
            delta = Decimal(str(order["amount"])) - Decimal(str(order["gross"])) * Decimal(str(rate))
            result["check"] = "review" if delta > Decimal("0.01") else "within"
    return result


def same_shape(order, instance):
    cfg = order["cfg"] or ""
    spec = instance["spec"]
    if not spec:
        return False
    exact = re.search(r"实例规格[:：]\s*(ecs\.[\w.-]+)", cfg)
    if exact:
        return exact[1] == spec
    family = re.search(r"实例规格族[:：]\s*(ecs\.[\w-]+)", cfg)
    shape = re.search(r"实例规格[:：]\s*(\d+)核\s*(\d+)G", cfg)
    return bool(family and shape and family[1] == spec.rsplit(".", 1)[0]
                and int(shape[1]) == instance.get("cpu")
                and int(shape[2]) * 1024 == instance.get("memory"))


def renewal_report(db, scope, fleet, contracts, today=None):
    today = today or datetime.now(TZ).date()
    instances = {r["instance_id"]: r for r in fleet["items"] if r.get("charge_type") == "PrePaid"}
    if not instances:
        return []
    orders = db.query(
        f"""SELECT instance_id, item, billing_date AS day, service_period AS period, service_period_unit AS unit,
                   billing_item, instance_config AS cfg, pretax_amount AS amount,
                   JSON_UNQUOTE(JSON_EXTRACT(raw_data,'$.CommodityCode')) AS code,
                   CAST(JSON_UNQUOTE(JSON_EXTRACT(raw_data,'$.PretaxGrossAmount')) AS DECIMAL(26,12)) AS gross
            FROM bill_items WHERE account_id=%s AND product_code='ecs' AND currency='CNY'
              AND subscription_type='Subscription' AND ((item='SubscriptionOrder' AND pretax_amount>0) OR (item='Refund' AND pretax_amount<0))
              AND billing_date BETWEEN %s AND %s
              AND instance_id IN ({','.join(['%s'] * len(instances))})
            ORDER BY billing_date DESC, id DESC""",
        (scope, str(today - timedelta(days=365)), str(today), *instances))
    groups = {}
    refunds = {}
    for order in orders:
        if order["item"] == "Refund":
            key = (order["instance_id"], str(order["day"]))
            refunds[key] = refunds.get(key, 0) + order["amount"]
            continue
        groups.setdefault(order["instance_id"], {}).setdefault(str(order["day"]), []).append(order)

    result = []
    for iid, instance in instances.items():
        expiry = instance.get("expires_at")
        remaining = (datetime.fromisoformat(expiry).astimezone(TZ).date() - today).days if expiry else None
        row = dict(instance_id=iid, name=instance["name"], spec=instance["spec"], region=instance["region"],
                   expires=expiry, days=remaining, check="no_order")
        result.append(row)
        for day, lines in groups.get(iid, {}).items():
            order = lines[0]
            if "day" not in row:
                row.update(day=day, amount=round(float(sum(x["amount"] for x in lines)), 2))
                if all(x["gross"] is not None for x in lines):
                    row["gross"] = float(sum(x["gross"] for x in lines))
                if (iid, day) in refunds:
                    row["refund"] = float(refunds[iid, day])
                if len(lines) > 1:
                    row["check"] = "multiple"
                else:
                    row.update(period=order["period"], unit=order["unit"])
                    if order["gross"] and order["gross"] > 0:
                        row["paid_rate"] = float(order["amount"]) / float(order["gross"])
                    row.update(compare(order, instance, contracts))
            if (len(lines) == 1 and months(order) == 1 and order["code"] == "vm"
                    and not order["billing_item"] and same_shape(order, instance)):
                row.update(reference_day=day, reference=round(float(order["amount"]), 2))
                break
    return sorted(result, key=lambda r: (r["days"] is None, r["days"], r["instance_id"]))


def collect_parts(fetcher, rows):
    """One strict cloud request per order date. Never replace the daily bill ledger."""
    grouped = {}
    for row in rows:
        if row.get("day"):
            grouped.setdefault(row["day"], set()).add(row["instance_id"])
    data = {}
    for day, ids in grouped.items():
        try:
            records = fetcher.fetch_instance_bill(
                day[:7], billing_date=day, granularity="DAILY", strict=True,
                subscription_items=True, page_size=100)
        except Exception:
            for iid in ids:
                data[iid] = {"day": day, "error": "unavailable"}
            continue
        for iid in ids:
            lines = []
            for r in records:
                if (r.get("InstanceID") != iid or r.get("BillingDate") != day
                        or r.get("ProductCode") != "ecs" or r.get("Item") != "SubscriptionOrder"
                        or r.get("Currency") != "CNY" or r.get("SubscriptionType") != "Subscription"):
                    continue
                lines.append(dict(day=day, billing_item=r.get("BillingItem"), code=r.get("CommodityCode"),
                                  period=r.get("ServicePeriod"), unit=r.get("ServicePeriodUnit"),
                                  spec=r.get("InstanceSpec"), gross=r.get("PretaxGrossAmount"),
                                  amount=r.get("PretaxAmount")))
            data[iid] = {"day": day, "lines": lines}
    return data


def reconcile_parts(row, entry, instance, contracts):
    if not entry or entry.get("day") != row.get("day"):
        return {}
    lines = entry.get("lines")
    if not lines:
        return {"check": "unavailable"}
    total = Decimal(0)
    listed = Decimal(0)
    parts = []
    for line in lines:
        try:
            gross = Decimal(str(line["gross"]))
            amount = Decimal(str(line["amount"]))
        except InvalidOperation:
            return {"check": "unavailable"}
        if not gross.is_finite() or not amount.is_finite() or min(gross, amount) < 0:
            return {"check": "unavailable"}
        if gross == amount == 0:
            continue
        total += amount
        listed += gross
        item = line["billing_item"]
        result = {"check": "scope"}
        if item in ("实例", "系统盘", "数据盘") and line["spec"] == instance["spec"]:
            result = compare(dict(line, cfg="实例规格:" + str(line["spec"])), instance, contracts, item)
        parts.append(dict(item=item or "—", gross=float(gross), amount=float(amount), **result))
    if (not parts or abs(total - Decimal(str(row["amount"]))) > Decimal("0.01")
            or (row.get("gross") is not None and abs(listed - Decimal(str(row["gross"]))) > Decimal("0.01"))):
        return {"check": "mismatch", "parts_total": float(total), "parts_gross": float(listed)}
    states = {p["check"] for p in parts}
    status = "review" if "review" in states else "within" if states == {"within"} else "partial"
    return {"parts": parts, "check": status}


def report_with_parts(db, config, fleet, contracts, refresh=False):
    from cloudlens.core.cache import CacheManager
    from cloudlens.core.services.utilization import cache_type

    scope = f"{config.access_key_id[:10]}-{config.name}"
    rows = renewal_report(db, scope, fleet, contracts)
    if not rows or config.provider != "aliyun":
        return rows
    cache = CacheManager(ttl_seconds=86400)
    key = "parts_" + cache_type(config)
    if refresh:
        from cloudlens.core.bill_fetcher import BillFetcher

        fetcher = BillFetcher(config.access_key_id, config.access_key_secret)
        data = collect_parts(fetcher, rows)
        cache.set(resource_type=key, account_name=config.name, data=data)
    else:
        data = cache.get(resource_type=key, account_name=config.name) or {}
    instances = {r["instance_id"]: r for r in fleet["items"]}
    for row in rows:
        iid = row["instance_id"]
        result = reconcile_parts(row, data.get(iid), instances[iid], contracts)
        if result:
            row.pop("candidate_rate", None)
            row.update(result)
    return rows
