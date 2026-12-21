"""Account planning, independent of transport and storage."""

from calendar import monthrange
from collections import defaultdict
from datetime import date
from decimal import Decimal as D, ROUND_HALF_UP
from statistics import median
import re
from dateutil.relativedelta import relativedelta

CENT = D(".01")


def money(value):
    return D(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def spread(amount, weights):
    if len(weights) != 12 or any(w < 0 for w in weights) or sum(weights) <= 0:
        raise ValueError("月度权重必须为 12 项且合计大于零")
    result = []
    previous = D(0)
    for n in range(1, 13):
        cumulative = money(amount * sum(weights[:n]) / sum(weights))
        result.append(cumulative - previous)
        previous = cumulative
    return result


def rolling(series, today, growth=0):
    """Compare two daily-rate models on unseen months, then refit without partial months."""
    start = today.replace(day=1)
    history = []
    for i in range(1, 25):
        first = start - relativedelta(months=i)
        value = series.get(str(first)[:7])
        if value is None:
            break
        history.insert(0, (first, D(str(value)) / monthrange(first.year, first.month)[1]))
    if len(history) < 3:
        return dict(months=[], model="missing", samples=len(history), errors={})

    def predict(h, model):
        rates = [v for d, v in h]
        if model == "median":
            return median(rates[-3:])
        return (
            max(D(0), rates[-1] + median([v - u for u, v in zip(rates[-4:-1], rates[-3:])]))
            if len(h) > 3
            else rates[-1]
        )

    errors = {}
    for method in ["median", "trend"]:
        test = range(max(3, len(history) - 6), len(history))
        denominator = sum(abs(history[i][1]) for i in test)
        if denominator:
            errors[method] = money(
                100 * sum(abs(history[i][1] - predict(history[:i], method)) for i in test) / denominator
            )
    model = min(errors, key=errors.get) if len(history) >= 6 and errors else "median"
    rate = predict(history, model)
    months = []
    for i in range(1, 13):
        day = start + relativedelta(months=i)
        days = monthrange(day.year, day.month)[1]
        months.append(dict(month=str(day)[:7], amount=money(max(0, rate) * days * (1 + D(str(growth)) / 100) ** i)))
    return dict(months=months, model=model, errors=errors, samples=len(history), tests=min(6, len(history) - 3))


def prioritize(tasks, confirmed):
    grouped = defaultdict(list)
    for task in tasks:
        grouped[task["instance"] or task["id"]].append(task)
    rows = []
    for items in grouped.values():
        for r in items:
            net = confirmed.get(r["id"])
            state = (
                "verified"
                if net is not None
                else "verify"
                if r["executed"]
                else "overlap"
                if len(items) > 1
                else "review"
                if not r["annual"]
                else "candidate"
            )
            rows.append(
                dict(id=r["id"], title=r["title"], instance=r["instance"], annual=r["annual"], state=state, net=net)
            )
    order = ["verify", "candidate", "overlap", "review", "verified"]
    return sorted(rows, key=lambda r: (order.index(r["state"]), -r["annual"], r["id"]))


def match_rate(row, contracts):
    return _match(row, contracts)[:2]


def _match(row, contracts, references=None):
    from cloudlens.core.services.renewals import months

    candidates = set()
    reason = 0
    for ci, c in enumerate(contracts, 1):
        rules = c.get("rules") or {}
        start = max(str(c.get("effective_from") or ""), str(rules.get("pricing_from") or ""))
        if not start or not start <= row["day"] <= str(c.get("effective_to") or ""):
            continue
        for ti, term in enumerate(rules.get("price_terms", []), 1):
            if not term.get("code") or term["code"] != row["code"]:
                continue
            reason = max(reason, 1)
            if term["target"] != "整单" and term["target"] != row["part"]:
                continue
            reason = max(reason, 2)
            families = term.get("families") or []
            if families and (row.get("spec") or "").rsplit(".", 1)[0] not in families:
                continue
            reason = max(reason, 3)
            duration = term.get("duration")
            if duration != "不限时长" and not any(
                months(row) == int(n) * (12 if u == "年" else 1)
                for n, u in re.findall(r"(\d+)(个月|年)", duration or "")
            ):
                continue
            reason = max(reason, 4)
            rate = term.get("payable")
            if rate and 0 < float(rate) <= 1:
                candidates.add(D(str(rate)))
                if references is not None:
                    references.add((ci, ti))
    if not candidates:
        reasons = [
            "当日无匹配商品条款",
            "计费项不匹配或未拆分",
            "规格族不匹配或缺失",
            "期限不匹配或缺失",
            "缺少有效应付比例",
        ]
        return ("scope" if reason else "outside"), None, reasons[reason]
    if len(candidates) > 1:
        return "scope", None, "多条适用折扣冲突"
    rate = candidates.pop()
    if row["gross"] is None or row["gross"] <= 0:
        return "scope", None, "原价缺失或非正数"
    if row["amount"] - row["gross"] * rate > CENT:
        return "review", rate, "应付超过合同价一分以上"
    return "within", rate, "未超合同价"


def audit(rows, contracts):
    groups = defaultdict(lambda: dict(count=0, amount=D(0), gross=D(0), difference=D(0)))
    for row in rows:
        status, rate, reason = _match(row, contracts)
        k = (row["product"], row["code"], row["instance"], row["part"], status, rate, reason)
        group = groups[k]
        group["first"] = min(group.get("first", row["day"]), row["day"])
        group["last"] = max(group.get("last", row["day"]), row["day"])
        group["count"] += 1
        group["amount"] += row["amount"]
        group["gross"] += row["gross"] or 0
        if status == "review":
            group["difference"] += row["amount"] - row["gross"] * rate
    data = [
        dict(product=k[0], code=k[1], instance=k[2], part=k[3], status=k[4], rate=k[5], reason=k[6], **v)
        for k, v in groups.items()
    ]
    return sorted(
        data,
        key=lambda r: (["review", "scope", "outside", "within"].index(r["status"]), -r["difference"], -r["amount"]),
    )


def distribute(lines, rules):
    from .ownership import weights

    matchers = {(r["field_name"], r["source_value"]): r["targets"] for r in rules}
    totals = {}
    for dimension in ("department", "project"):
        values = defaultdict(D)
        for r in lines:
            for label, ratio in weights(r, dimension, matchers):
                values[label] += r["amount"] * ratio
        totals[dimension] = [dict(name=k, amount=v) for k, v in sorted(values.items(), key=lambda kv: -kv[1])]
    return totals


def explain_change(lines):
    delta = defaultdict(lambda: [D(0), D(0)])
    for r in lines:
        delta[r["product"], r["instance"], r["item"]][r["period"]] += r["amount"]
    rows = []
    for (product, iid, item), (before, after) in delta.items():
        diff = after - before
        if abs(diff) < CENT:
            continue
        reason = (
            "refund"
            if item == "Refund"
            else "order"
            if item == "SubscriptionOrder"
            else "appeared"
            if not before
            else "absent"
            if not after
            else "usage"
        )
        rows.append(
            dict(product=product, instance=iid, item=item, reason=reason, before=before, after=after, delta=diff)
        )
    return sorted(rows, key=lambda x: -abs(x["delta"]))


def sync_details(db, key, config, days):
    from cloudlens.core.bill_fetcher import BillFetcher
    from .finance import read, TZ
    from datetime import datetime
    import json

    fetcher = BillFetcher(config.access_key_id, config.access_key_secret)
    for stamp in days:
        day = date.fromisoformat(stamp)
        data = fetcher.fetch_instance_bill(
            stamp[:7], billing_date=stamp, granularity="DAILY", strict=True, all_items=True, page_size=100
        )
        lines = [
            dict(
                product=x.get("ProductCode"),
                instance=x.get("InstanceID"),
                code=x.get("CommodityCode"),
                item=x.get("Item"),
                period=x.get("ServicePeriod"),
                unit=x.get("ServicePeriodUnit"),
                billing_item=x.get("BillingItem"),
                amount=x.get("PretaxAmount"),
                gross=x.get("PretaxGrossAmount"),
                spec=x.get("InstanceSpec"),
            )
            for x in data
            if x.get("Currency") == "CNY" and x.get("Item") in ("SubscriptionOrder", "PayAsYouGoBill")
        ]
        if not lines:
            continue
        period = stamp[:7]
        snapshot = read(db, key, day, "allparts").get(period, {}).get("rows", {})
        snapshot[stamp] = lines
        db.execute(
            """INSERT INTO finance_snapshot VALUES(%s,%s,'allparts',%s,%s,%s)
        ON DUPLICATE KEY UPDATE through_day=GREATEST(through_day,VALUES(through_day)),payload=VALUES(payload),checked=VALUES(checked)""",
            (key, period, max(snapshot), json.dumps(snapshot, default=str), datetime.now(TZ).replace(tzinfo=None)),
        )
