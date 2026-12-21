"""Account-scoped snapshots. Publish only complete pages, never raw bank details."""

import json
import logging
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256

from dateutil.relativedelta import relativedelta
from .renewal_cause import TZ

ZERO = Decimal(0)
DAY = timedelta(days=1)


def ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS finance_snapshot (
        scope VARCHAR(100) NOT NULL, period CHAR(7) NOT NULL, kind VARCHAR(12) NOT NULL,
        through_day DATE NOT NULL, payload JSON NOT NULL, checked DATETIME NOT NULL,
        PRIMARY KEY(scope,period,kind))""")
    db.execute("""CREATE TABLE IF NOT EXISTS finance_plans (
        scope VARCHAR(100) NOT NULL, instance VARCHAR(150) NOT NULL, expires DATE NOT NULL,
        pay_day DATE NOT NULL, amount DECIMAL(16,2) NOT NULL, actor VARCHAR(120) NOT NULL,
        updated DATETIME NOT NULL, PRIMARY KEY(scope,instance,expires))
        CHARACTER SET utf8mb4 COLLATE utf8mb4_bin""")
    db.execute("""CREATE TABLE IF NOT EXISTS finance_limits (
        scope VARCHAR(100) NOT NULL, period CHAR(7) NOT NULL,
        resource DECIMAL(16,2), cash DECIMAL(16,2), threshold INT NOT NULL,
        actor VARCHAR(120) NOT NULL, updated DATETIME NOT NULL,
        PRIMARY KEY(scope,period))""")


def months(today, count=6):
    return [today.replace(day=1) - relativedelta(months=i) for i in reversed(range(count))]


def read(db, scope, first, kind):
    result = {}
    for r in db.query(
        """SELECT period,through_day,payload,checked FROM finance_snapshot
            WHERE scope=%s AND period>=%s AND kind=%s""",
        (scope, str(first)[:7], kind),
    ):
        payload = r["payload"]
        result[r["period"]] = dict(
            end=r["through_day"],
            checked=r["checked"],
            rows=json.loads(payload) if isinstance(payload, str) else payload,
        )
    return result


def pages(client, first, end, cash):
    from aliyunsdkbssopenapi.request.v20171214.QueryInstanceGaapCostRequest import QueryInstanceGaapCostRequest
    from aliyunsdkbssopenapi.request.v20171214.QueryAccountTransactionDetailsRequest import (
        QueryAccountTransactionDetailsRequest,
    )

    token = None
    items = []
    total = None
    for n in range(1, 501):
        if cash:
            req = QueryAccountTransactionDetailsRequest()
            req.set_CreateTimeStart(str(first))
            req.set_CreateTimeEnd(str(end + DAY))
            if token:
                req.set_NextToken(token)
        else:
            req = QueryInstanceGaapCostRequest()
            req.set_BillingCycle(str(first)[:7])
            req.set_PageNum(n)
            req.set_PageSize(100)
        raw = json.loads(client.do_action_with_exception(req), parse_float=Decimal)
        if raw.get("Code") != "Success" or not raw.get("Data"):
            raise ValueError("Unavailable")
        data = raw["Data"]
        count = int(data["TotalCount"])
        if total is not None and count != total:
            raise ValueError("Changed during pagination")
        total = count
        batch = data["AccountTransactionsList"]["AccountTransactionsList"] if cash else data["Modules"]["Module"]
        items.extend(batch)
        token = data.get("NextToken")
        if len(items) == count and not token:
            return items
        if not batch or (cash and not token) or len(items) > count:
            break
    raise ValueError("Incomplete")


def fingerprint(value):
    return sha256(str(value).encode()).hexdigest()


def number(value):
    result = Decimal(str(value).replace(",", ""))
    if not result.is_finite():
        raise ValueError("Invalid amount")
    return result


def cash_rows(items, first, end):
    result = []
    seen = set()
    for x in items:
        if x["FundType"] != "Cash":
            continue
        identity = (x["TransactionNumber"], x["RecordID"], x["TransactionFlow"], x["TransactionChannel"])
        if identity in seen:
            raise ValueError("Duplicate transaction")
        seen.add(identity)
        # This BSS endpoint renders the account's wall clock with a trailing Z.
        # Keep the returned accounting date; do not apply a second UTC+8 shift.
        stamp = x["TransactionTime"][:19]
        if not first <= datetime.fromisoformat(stamp).date() <= end:
            raise ValueError("Transaction outside interval")
        kind = {
            ("Consumption", "Expense"): "expense",
            ("Refund", "Income"): "refund",
            ("Payment", "Income"): "deposit",
        }.get((x["TransactionType"], x["TransactionFlow"]), "other")
        result.append(
            dict(
                time=stamp,
                kind=kind,
                channel=x["TransactionChannel"],
                amount=str(abs(number(x["Amount"]))),
                record=fingerprint(x["RecordID"]),
            )
        )
    return result


def gaap_rows(items, first):
    if not items:
        raise ValueError("Empty GAAP")
    result = []
    for x in items:
        if x["BillingCycle"] != str(first)[:7] or x["Currency"] != "CNY":
            raise ValueError("Unexpected GAAP basis")
        result.append(
            dict(
                product=x["ProductCode"],
                instance=x.get("InstanceID") or "",
                item=x["BillType"],
                order=x.get("OrderType"),
                start=str(x.get("UsageStartDate"))[:10],
                end=str(x.get("UsageEndDate"))[:10],
                day=str(x.get("PayTime"))[:10],
                amount=str(number(x["PretaxAmount"])),
                cost=str(number(x["MonthGaapPretaxAmount"])),
                discount=str(number(x["MonthGaapPricingDiscount"]))
                if x.get("MonthGaapPricingDiscount") is not None
                else None,
            )
        )
    return result


def reporting_months(today, first_bill):
    # Preserve the previous completed year until its archive can be produced.
    earliest = max(today.replace(year=today.year - 1, month=1, day=1), first_bill.replace(day=1))
    count = (today.year - earliest.year) * 12 + today.month - earliest.month + 1
    return months(today, max(0, count))


def sync(db, scope, config, today, since=None):
    from cloudlens.core.bill_fetcher import BillFetcher

    ensure(db)
    client = BillFetcher(config.access_key_id, config.access_key_secret).client
    failures = []
    if since is None:
        earliest = db.query_one(
            "SELECT MIN(day) first_day FROM bill_sync_days WHERE account_id=%s AND verified=1", (scope,)
        )
        value = (earliest or {}).get("first_day")
        since = date.fromisoformat(str(value)[:10]) if value else months(today, 7)[0]
    periods = reporting_months(today, since)
    if not periods:
        return []
    for kind in ("cash", "gaap"):
        existing = read(db, scope, periods[0], kind)
        for first in reversed(periods):
            end = min(first + relativedelta(months=1) - DAY, today - DAY)
            period = str(first)[:7]
            if end < first or (kind == "gaap" and first == today.replace(day=1)):
                continue
            old = existing.get(period)
            if old and old["end"] == end and (today - end).days > 7:
                continue
            try:
                raw = pages(client, first, end, kind == "cash")
                rows = cash_rows(raw, first, end) if kind == "cash" else gaap_rows(raw, first)
                db.execute(
                    """INSERT INTO finance_snapshot VALUES(%s,%s,%s,%s,%s,%s)
                    ON DUPLICATE KEY UPDATE through_day=VALUES(through_day),payload=VALUES(payload),
                    checked=VALUES(checked)""",
                    (scope, period, kind, end, json.dumps(rows), datetime.now(TZ).replace(tzinfo=None)),
                )
            except Exception as exc:
                failures.append((kind, period, type(exc).__name__))
                logging.warning("Finance sync incomplete %s %s %s", kind, period, type(exc).__name__)
    return failures


def attach_gaap(rows, snapshots):
    def bill_key(r):
        return r["billing_date"], r["product_code"], r["instance_id"], r["pretax_amount"]

    periods = defaultdict(set)
    cancellations = set()
    aliases = {"emapreduce": "emr", "aidbs": "hdm", "cms": "grafana", "mpapi": "mpapi-mt9-dt57"}
    for snapshot in snapshots.values():
        grouped = defaultdict(list)
        for r in snapshot["rows"]:
            if r["item"] == "Refund" and number(r["amount"]) < 0:
                cancellations.add((r["day"], r["product"], r["instance"], number(r["amount"])))
            if r["item"] != "SubscriptionOrder" or not r["instance"]:
                continue
            try:
                start, end = date.fromisoformat(r["start"]), date.fromisoformat(r["end"])
            except ValueError:
                continue
            if 0 < (end - start).days <= 3660 and r["day"] < r["end"]:
                for code in {r["product"], aliases.get(r["product"], r["product"])}:
                    grouped[r["day"], code, r["instance"], start, end].append(number(r["amount"]))
        for (day, code, iid, start, end), amounts in grouped.items():
            periods[day, code, iid, sum(amounts)].add((start, end))
    refunds = defaultdict(Decimal)
    for row in rows:
        if row.get("item") == "Refund":
            refunds[bill_key(row)[:3]] += row["pretax_amount"]
    bills = [r for r in rows if r.get("item") == "SubscriptionOrder" and r["pretax_amount"] > 0]
    counts = Counter(map(bill_key, bills))
    for row in bills:
        key = bill_key(row)
        # A refunded subscription can have an earlier actual end in a later GAAP statement.
        # Preserve the original daily rate and recognize the balance on the final day.
        terms = periods[key]
        if row.get("service_start"):
            terms = terms | {(row["service_start"], row["service_end"])}
        if counts[key] == 1 and len(terms) == 2 and len({t[0] for t in terms}) == 1:
            (origin, cutoff), (_, original) = sorted(terms)
            refund_key = (str(cutoff - DAY), key[1], key[2])
            if (*refund_key, refunds.get(refund_key)) in cancellations:
                row.update(service_start=origin, service_end=original, settled=cutoff)
                continue
        if "service_start" not in row and counts[key] == 1 and len(periods[key]) == 1:
            row["service_start"], row["service_end"] = next(iter(periods[key]))
        elif "service_start" not in row and counts[key] == 1 and not periods[key]:
            # A single billed amount may contain both a reversed one-day charge
            # and a net upgrade. Require independent GAAP evidence for each.
            reversal = -refunds.get(key[:3], ZERO)
            remaining = key[3] - reversal
            if reversal <= 0 or remaining <= 0:
                continue
            billed = date.fromisoformat(key[0])
            net = periods[(*key[:3], remaining)]
            if periods[(*key[:3], reversal)] != {(billed, billed + DAY)} or len(net) != 1:
                continue
            duplicate = row.copy()
            for field in ("pretax_amount", "gross", "discount", "original", "paid"):
                if row.get(field) is not None:
                    duplicate[field] = row[field] * reversal / key[3]
                    row[field] -= duplicate[field]
            duplicate.update(service_start=billed, service_end=billed + DAY)
            row["service_start"], row["service_end"] = next(iter(net))
            rows.append(duplicate)


def sync_parts(db, scope, config, today):
    from cloudlens.core.bill_fetcher import BillFetcher
    from cloudlens.core.services.renewals import collect_parts

    fetcher = BillFetcher(config.access_key_id, config.access_key_secret)
    first = months(today)[0]
    orders = db.query(
        """SELECT DISTINCT billing_date day,instance_id FROM bill_items WHERE account_id=%s
        AND billing_date BETWEEN %s AND %s AND product_code='ecs' AND currency='CNY'
        AND item='SubscriptionOrder' AND pretax_amount>0""",
        (scope, str(first), str(today - DAY)),
    )
    existing = read(db, scope, first, "parts")
    grouped = defaultdict(list)
    for row in orders:
        grouped[row["day"]].append(row)
    for day, items in grouped.items():
        period = day[:7]
        data = existing.setdefault(period, dict(rows={}))["rows"]
        if day < str(today - 3 * DAY) and all(data.get(day, {}).get(x["instance_id"], {}).get("lines") for x in items):
            continue
        fresh = collect_parts(fetcher, items)
        if not fresh or any(v.get("error") for v in fresh.values()):
            continue
        data[day] = fresh
        db.execute(
            """INSERT INTO finance_snapshot VALUES(%s,%s,'parts',%s,%s,%s)
            ON DUPLICATE KEY UPDATE through_day=VALUES(through_day),payload=VALUES(payload),
            checked=VALUES(checked)""",
            (scope, period, today - DAY, json.dumps(data, default=str), datetime.now(TZ).replace(tzinfo=None)),
        )


def cash_summary(snapshot, parents):
    totals = defaultdict(Decimal)
    expenses = defaultdict(Decimal)
    for row in snapshot["rows"]:
        amount = number(row["amount"])
        totals[row["kind"]] += amount
        if row["kind"] == "expense":
            expenses[row["record"]] += amount
    net = totals["expense"] - totals["refund"] if not totals["other"] else None
    matches = {key for key, value in parents.items() if value == expenses.get(key)}
    return dict(
        expense=totals["expense"],
        refund=totals["refund"],
        deposit=totals["deposit"],
        other=totals["other"],
        net=net,
        through=snapshot["end"],
        matched=len(matches),
        orders=len(parents),
        matched_amount=sum((parents[k] for k in matches), ZERO),
        rows=[
            dict(
                time=r["time"],
                channel=r["channel"],
                kind=r["kind"],
                amount=number(r["amount"]),
                matched=r["kind"] == "expense" and r["record"] in matches,
            )
            for r in snapshot["rows"]
        ],
    )


def risk(amount, limit, threshold, projection=None):
    if limit is None:
        return "unset"
    if amount is None:
        return "unknown"
    if limit == 0:
        return "over" if amount > 0 else "projected" if projection and projection > 0 else "ok"
    if amount >= limit:
        return "over"
    if projection is not None and projection >= limit:
        return "projected"
    return "near" if amount * 100 >= limit * threshold else "ok"


def series(rows):
    values = defaultdict(Decimal)
    for row in rows:
        values[row["product"], row["instance"], row["item"]] += number(row["cost"])
    return values


def changes(current, prior, n, base_days):
    now = sum(current.values(), ZERO)
    before = sum(prior.values(), ZERO) * n / base_days
    delta = now - before
    details = []
    products = defaultdict(lambda: defaultdict(Decimal))
    for k in sorted(current.keys() | prior.keys()):
        amount = current.get(k, ZERO)
        base = prior.get(k, ZERO) * n / base_days
        diff = amount - base
        products[k[0]][k[2]] += diff
        if abs(diff) < Decimal("0.01"):
            continue
        product, instance, item = k
        details.append(
            dict(
                product=product,
                instance=instance,
                item=item,
                amount=amount,
                base=base,
                delta=diff,
                reason="new" if not base else "gone" if not amount else "changed",
            )
        )
    details.sort(key=lambda x: abs(x["delta"]), reverse=True)
    drivers = []
    for product, parts in products.items():
        net = sum(parts.values(), ZERO)
        if abs(net) < 1:
            continue
        components = [
            dict(item=item, delta=value)
            for item, value in sorted(parts.items(), key=lambda x: abs(x[1]), reverse=True)
            if abs(value) >= Decimal("0.01")
        ]
        drivers.append(
            dict(
                product=product,
                delta=net,
                components=components,
                item=components[0]["item"] if len(components) == 1 else "net",
            )
        )
    drivers.sort(key=lambda x: abs(x["delta"]), reverse=True)
    return dict(
        delta=delta,
        base=before,
        drivers=drivers[:6],
        alert=delta >= max(1000, abs(before) * Decimal(".10")),
        details=details[:15],
    )


def contract_savings(items, rows, contracts):
    from cloudlens.core.services.renewals import reconcile_parts

    bills = defaultdict(list)
    refunds = set()
    for row in rows:
        if row["product_code"] != "ecs":
            continue
        key = row["billing_date"], row["instance_id"]
        if row["item"] == "Refund":
            refunds.add(key)
        if row["item"] == "SubscriptionOrder" and row["pretax_amount"] > 0:
            bills[key].append(row)
    result = []
    for (day, iid), lines in bills.items():
        entry = items.get(day, {}).get(iid)
        if len(lines) != 1 or (day, iid) in refunds or not entry:
            continue
        specs = {x["spec"] for x in entry["lines"] if x.get("spec")}
        if len(specs) != 1:
            continue
        reconciled = reconcile_parts(
            dict(day=day, amount=lines[0]["pretax_amount"], gross=lines[0]["gross"]),
            entry,
            dict(spec=specs.pop()),
            contracts,
        )
        for part in reconciled.get("parts", []):
            rate = part.get("candidate_rate")
            if not rate or part["check"] != "within":
                continue
            gross = number(part["gross"])
            # Cap at the contractual rate. Additional promotions are not contract savings.
            value = min(gross - number(part["amount"]), gross * (1 - number(rate)))
            if value > 0:
                result.append(dict(day=day, instance=iid, item=part["item"], rate=rate, amount=value))
    return dict(
        amount=sum((p["amount"] for p in result), ZERO) if result else None,
        orders=len(bills),
        matched=len({(r["day"], r["instance"]) for r in result}),
        lines=result,
    )


def sync_terms(db, scope, config, days):
    from .renewal_cause import fetch

    for day in sorted(days):
        if not db.query_one(
            """SELECT 1 present FROM bill_items WHERE account_id=%s
                AND billing_date=%s AND item='SubscriptionOrder' AND pretax_amount>0 LIMIT 1""",
            (scope, str(day)),
        ):
            continue
        try:
            rows = fetch(config, day, purchases=True)
            if rows:
                db.execute(
                    """INSERT INTO finance_snapshot VALUES(%s,%s,%s,%s,%s,%s)
                    ON DUPLICATE KEY UPDATE payload=VALUES(payload),checked=VALUES(checked)""",
                    (
                        scope,
                        str(day)[:7],
                        "new" + str(day.day),
                        day,
                        json.dumps(rows),
                        datetime.now(TZ).replace(tzinfo=None),
                    ),
                )
        except Exception as exc:
            logging.warning("Service dates unavailable %s %s", day, type(exc).__name__)


def attach_purchases(db, scope, rows):
    data = db.query(
        """SELECT through_day,payload FROM finance_snapshot
        WHERE scope=%s AND kind LIKE 'new%%'""",
        (scope,),
    )
    attach_gaap(
        rows,
        {
            r["through_day"]: dict(rows=json.loads(r["payload"]) if isinstance(r["payload"], str) else r["payload"])
            for r in data
        },
    )


def resource_forecast(rows, valid, current, end, cost, outlook):
    """Include unused paid service days exactly once; never repeat refunds or purchases."""
    from .analysis import allocation, service_days

    if cost is None or not outlook or not end or str(end) != outlook["through"]:
        return None
    last = current + relativedelta(months=1) - DAY
    future = ZERO
    for row in rows:
        if row["subscription_type"] != "Subscription" or row["pretax_amount"] <= 0:
            continue
        billed = date.fromisoformat(row["billing_date"])
        if billed not in valid or billed > end:
            continue
        origin = row.get("service_start", billed)
        duration = (
            (row["service_end"] - origin).days
            if "service_end" in row
            else service_days(billed, row["service_period"], row["service_period_unit"])
        )
        if duration:
            future += allocation(row["pretax_amount"], origin, duration, end + DAY, last, row.get("settled"))
    return cost + future + sum(p["amount"] for p in outlook["estimates"])
