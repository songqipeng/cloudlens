from collections import defaultdict
from datetime import date
from decimal import Decimal
import json
from dateutil.relativedelta import relativedelta

from cloudlens.core.billing import finance as f
from cloudlens.core.billing.analysis import analyze, DAY
from web.backend.services.verified_costs import period_rows, overview


def contract_basis(db, config):
    from cloudlens.core.framework_contract import SavingsOpportunityScanner
    from cloudlens.core.services.renewal_history import basis, ensure_history
    from cloudlens.core.services.renewal_watch import watch_key

    ensure_history(db)
    active = [r for r in SavingsOpportunityScanner().store.list_contracts(config.name) if r["status"] == "active"]
    return basis(db, watch_key(config), active)


def rules(db, config):
    return contract_basis(db, config)[0]


def report(snap, config):
    from web.backend.api.v1.savings_tasks import monthly_data

    db, key, today, valid, quality = snap
    periods = f.months(today, 7)
    current = periods[-1]
    end = quality["latest"]
    data = f.read(db, key, periods[0], "gaap")
    cash = f.read(db, key, periods[1], "cash")
    parts = f.read(db, key, periods[1], "parts")
    rows = period_rows(db, key, config, periods[1], end) if end else []
    by_month = defaultdict(list)
    for r in rows:
        if date.fromisoformat(r["billing_date"]) in valid:
            by_month[r["billing_date"][:7]].append(r)
    parents = defaultdict(lambda: defaultdict(Decimal))
    for order in db.query(
        "SELECT day,details FROM billing_renewal_periods WHERE account_id=%s AND day>=%s", (key, periods[1])
    ):
        lines = order["details"]
        for line in json.loads(lines) if isinstance(lines, str) else lines:
            parents[str(order["day"])[:7]][f.fingerprint(line["parent"])] += f.number(line["amount"])
    savings = {m["month"]: m["net"] for m in monthly_data(db, key, today)}
    contracts = rules(db, config)
    history = []
    for start in periods[1:]:
        month = str(start)[:7]
        previous = start - relativedelta(months=1)
        prior = str(previous)[:7]
        length = (start + relativedelta(months=1) - start).days
        result = dict(
            month=month,
            cost=None,
            discount=None,
            days=length,
            change=None,
            official=False,
            optimization=savings.get(month),
            cash=f.cash_summary(cash[month], parents[month]) if month in cash else None,
            contract=f.contract_savings(parts.get(month, {}).get("rows", {}), by_month[month], contracts),
        )
        if month in data:
            lines = data[month]["rows"]
            values = f.series(lines)
            result.update(
                official=True,
                cost=sum(values.values()),
                discount=sum(f.number(r["discount"]) for r in lines)
                if all(r["discount"] is not None for r in lines)
                else None,
            )
            if prior in data:
                result["change"] = f.changes(values, f.series(data[prior]["rows"]), length, (start - previous).days)
        elif start == current and end and end >= start and (today - end).days <= 2:
            subset = [r for r in rows if r["subscription_type"] == "Subscription" or r["billing_date"] >= str(previous)]
            for r in subset:
                r["driver"] = (r["product_code"] or "—", r["instance_id"] or "", r["item"] or "")
            calc = analyze(subset, valid, start, end, "driver", previous)
            if not calc["gaps"] and calc["charged"] == sum(valid[start + i * DAY] for i in range(end.day)):
                result.update(cost=calc["accrued"], discount=calc["accrued_discount"], days=end.day)
                if not calc["previous_gaps"] and calc["prior_end"] < start:
                    result["change"] = f.changes(
                        {r["name"]: r["accrued"] for r in calc["rows"]},
                        {r["name"]: r["base_accrued"] for r in calc["rows"]},
                        end.day,
                        end.day,
                    )
        history.append(result)
    from web.backend.services.operations import ensure_versions, records, payment_schedule

    ensure_versions(db)
    limits = db.query_one(
        "SELECT resource,cash,threshold FROM finance_limits WHERE scope=%s AND period=%s", (key, str(current)[:7])
    )
    if not limits:
        plan = records(db, key, "annual").get(str(today.year))
        if plan:
            budget = plan["payload"]
            limits = dict(
                resource=Decimal(str(budget["costs"][today.month - 1])),
                cash=Decimal(str(budget["cashflow"][today.month - 1])),
                threshold=80,
                inherited=True,
            )
        else:
            limits = dict(resource=None, cash=None, threshold=80)
    latest = history[-1]
    resource = latest["cost"]
    net = latest["cash"]["net"] if latest["cash"] and latest["cash"]["through"] == today - DAY else None
    usage = overview(snap, include_outlook=True)["outlook"]
    forecast = f.resource_forecast(rows, valid, current, end, resource, usage)
    schedule = calendar(db, key, config, today)
    plans = payment_schedule(db, key)
    planned = sum(
        (Decimal(str(p["amount"])) for p in plans if str(today) <= p["day"] < str(current + relativedelta(months=1))),
        Decimal(0),
    )
    projection = net + planned if net is not None and planned is not None else None
    return dict(
        today=today,
        history=history,
        limits=limits,
        forecast=forecast,
        calendar=schedule,
        planned=planned,
        resource=f.risk(resource, limits["resource"], limits["threshold"], forecast),
        cash=f.risk(net, limits["cash"], limits["threshold"], projection),
    )


def calendar(db, key, config, today):
    from cloudlens.core.cache import CacheManager
    from cloudlens.core.services.utilization import cache_type
    from cloudlens.core.services.renewals import renewal_report
    from datetime import datetime

    fleet = CacheManager().get(cache_type(config), config.name)
    if not fleet or not fleet.get("checked"):
        return None
    checked = datetime.fromisoformat(fleet["checked"]).astimezone(f.TZ).date()
    if not 0 <= (today - checked).days <= 1:
        return None
    plans = {
        (r["instance"], r["expires"]): r
        for r in db.query(
            "SELECT instance,expires,pay_day,amount FROM finance_plans WHERE scope=%s AND expires>=%s", (key, today)
        )
    }
    entries = []
    unknown = 0
    for row in renewal_report(db, key, fleet, [], today):
        if row["days"] is None:
            unknown += 1
            continue
        expires = today + row["days"] * DAY
        plan = plans.get((row["instance_id"], expires))
        if row["days"] < 0 or (row["days"] > 90 and not plan):
            continue
        reference = (
            row.get("reference")
            if (row.get("reference_day") == row.get("day") and not row.get("refund") and row["check"] != "multiple")
            else None
        )
        entries.append(
            dict(
                instance=row["instance_id"],
                name=row["name"],
                expires=expires,
                reference=reference,
                day=plan["pay_day"] if plan else expires,
                planned=bool(plan),
                amount=plan["amount"] if plan else reference,
            )
        )
    return dict(
        checked=checked,
        unknown=unknown,
        partial=bool(fleet.get("failed_regions") or fleet.get("skipped")),
        entries=sorted(entries, key=lambda x: x["day"]),
    )
