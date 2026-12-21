"""Finance workbench. No cloud changes; statements are scoped by account and period."""

from datetime import date, datetime, timedelta
from decimal import Decimal as D
from collections import defaultdict
import json
from dateutil.relativedelta import relativedelta
from fastapi import HTTPException
from cloudlens.core.billing import planning as p
from cloudlens.core.billing.finance import read, cash_summary
from cloudlens.core.billing.ownership import read_rules
from cloudlens.core.bill_sync import TZ
from web.backend.services.verified_costs import snapshot, period_rows
from web.backend.services.finance_report import rules


def context(config):
    snap = snapshot(config, True)
    if not snap:
        raise HTTPException(422, "需要已核对的阿里云账单")
    db = snap[0]
    if not snap[3]:
        raise HTTPException(422, "当前账号没有已核对账单")
    from web.backend.api.v1.savings_tasks import storage

    storage(config.name)
    ensure_versions(db)
    return snap


def ensure_versions(db):
    db.execute("""CREATE TABLE IF NOT EXISTS ops_versions(
        scope VARCHAR(100),kind VARCHAR(32),subject VARCHAR(160),rev INT NOT NULL,
        payload JSON NOT NULL,actor VARCHAR(128),recorded DATETIME NOT NULL,
        PRIMARY KEY(scope,kind,subject,rev)) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin""")


def records(db, key, kind):
    values = {}
    for r in db.query(
        """SELECT subject,rev,payload,actor,recorded FROM ops_versions
        WHERE scope=%s AND kind=%s ORDER BY rev""",
        (key, kind),
    ):
        if isinstance(r["payload"], str):
            r["payload"] = json.loads(r["payload"])
        values[r["subject"]] = r
    return values


def put(db, key, kind, subject, rev, payload, actor):
    last = db.query_one(
        "SELECT MAX(rev) n FROM ops_versions WHERE scope=%s AND kind=%s AND subject=%s", (key, kind, subject)
    )
    if (last["n"] or 0) != rev:
        raise HTTPException(409, "版本已变更，请刷新")
    try:
        db.execute(
            "INSERT INTO ops_versions VALUES(%s,%s,%s,%s,%s,%s,%s)",
            (
                key,
                kind,
                subject,
                rev + 1,
                json.dumps(payload, default=str, ensure_ascii=False),
                actor,
                datetime.now(TZ).replace(tzinfo=None),
            ),
        )
    except Exception as exc:
        if getattr(exc, "errno", None) == 1062:
            raise HTTPException(409, "已保存其他版本，请刷新") from exc
        raise


def bounds(period):
    try:
        day = date.fromisoformat(period + "-01")
        if str(day)[:7] != period or day.year < 2000 or day.year > 2100:
            raise ValueError
    except ValueError:
        raise HTTPException(422, "账期格式应为 YYYY-MM")
    return day, day + relativedelta(months=1) - timedelta(days=1)


def statement(snap, config, period, with_business=False):
    db, key, today, valid, quality = snap
    start, last = bounds(period)
    if start >= today:
        raise HTTPException(422, "请选择已产生账单的月份")
    saved = db.query_one(
        "SELECT payload,actor,recorded FROM ops_versions WHERE scope=%s AND kind='close' AND subject=%s", (key, period)
    )
    if saved:
        data = saved["payload"]
        if isinstance(data, str):
            data = json.loads(data, parse_float=D)
        return {**data, "locked": True, "actor": saved["actor"], "recorded": saved["recorded"]}
    end = min(last, quality["latest"] or today - timedelta(days=1))
    if end < start:
        raise HTTPException(422, "本期尚无已核对账单")
    ownership = read_rules(db, key)
    rows = period_rows(db, key, config, start, end)
    bills = [
        {**r, "amount": r["pretax_amount"]}
        for r in rows
        if str(start) <= r["billing_date"] <= str(end) and date.fromisoformat(r["billing_date"]) in valid
    ]
    charged = sum((r["amount"] for r in bills), D(0))
    expected = sum(v for day, v in valid.items() if start <= day <= end)
    count = sum(start <= d <= end for d in valid)
    if charged != expected or not count:
        raise HTTPException(409, "账单与明细金额不一致或尚无核对数据")
    from cloudlens.core.billing.analysis import analyze

    accrued = analyze(rows, valid, start, end, "product_name", start - relativedelta(months=2))
    official = read(db, key, start, "gaap").get(period)
    ledger = read(db, key, start, "cash").get(period)
    cash = cash_summary(ledger, {}) if ledger else None
    unit = records(db, key, "units").get(period, {})
    usage = unit.get("payload", {})
    invoices = [
        dict(**x["payload"], rev=x["rev"])
        for x in records(db, key, "invoice").values()
        if x["payload"]["period"] == period and not x["payload"].get("void")
    ]
    from cloudlens.core.billing.closing import reconcile, allocate_gaap

    purchases = []
    for snapshot in db.query(
        "SELECT payload FROM finance_snapshot WHERE scope=%s AND period=%s AND kind LIKE 'new%%' AND through_day<=%s",
        (key, period, end),
    ):
        raw = snapshot["payload"]
        purchases.extend(json.loads(raw) if isinstance(raw, str) else raw)
    orders = []
    for entry in db.query(
        "SELECT day,details FROM billing_renewal_periods WHERE account_id=%s AND day BETWEEN %s AND %s",
        (key, start, end),
    ):
        lines = entry["details"]
        orders.extend((entry["day"], r) for r in (json.loads(lines) if isinstance(lines, str) else lines))
    invoiced = sum((D(str(r["amount"])) for r in invoices), D(0)) if invoices else None
    budget = records(db, key, "annual").get(str(start.year))
    cost = sum(D(r["cost"]) for r in official["rows"]) if official else accrued["accrued"]
    if official:
        accrued_allocation = allocate_gaap(
            official["rows"], [r for r in rows if date.fromisoformat(r["billing_date"]) in valid], ownership
        )
    else:
        accrued_allocation = {}
        for dimension in ("department", "project"):
            buckets = analyze(rows, valid, start, end, dimension, start - relativedelta(months=2), rules=ownership)
            accrued_allocation[dimension] = [
                dict(name=r["name"], amount=r["accrued"]) for r in buckets["rows"] if r["accrued"]
            ]
    for values in accrued_allocation.values():
        if abs(sum((v["amount"] for v in values), D(0)) - cost) > D("0.0001"):
            raise HTTPException(409, "摊销分摊与总成本不一致")
    business_data = None
    if with_business:
        from web.backend.services import business

        version = business.version(db, key, period)
        source = business.lines(official, rows, valid, start, end, start - relativedelta(months=2))
        business_data = business.report(db, key, period, version, source, ownership, cost)
    complete = count == last.day and last < today and (not official or str(official["end"]) == str(last))
    totals = defaultdict(D)
    for r in bills:
        totals[r["product_name"] or "—"] += r["amount"]
    return dict(
        period=period,
        business=business_data,
        budget_rev=budget["rev"] if budget else 0,
        resource_limit=budget["payload"]["costs"][start.month - 1] if budget else None,
        payment_limit=budget["payload"]["cashflow"][start.month - 1] if budget else None,
        locked=False,
        complete=complete,
        through=str(end),
        days=count,
        booked=charged,
        cost=cost,
        official=bool(official),
        net=cash["net"] if cash else None,
        cash_through=str(ledger["end"]) if ledger else None,
        invoiced=invoiced,
        checks=reconcile(bills, orders, ledger, charged, invoiced, end, purchases),
        accrued_allocation=accrued_allocation,
        gaap_through=str(official["end"]) if official else None,
        invoices=invoices,
        unit_rev=unit.get("rev", 0),
        usage=usage,
        unit_cost=cost / D(str(usage["volume"])) if usage and cost is not None else None,
        allocation=p.distribute(bills, ownership),
        rules=ownership,
        products=[dict(name=k, amount=v) for k, v in sorted(totals.items(), key=lambda x: -x[1])],
    )


def summary(snap, config, year):
    from web.backend.api.v1.savings_tasks import monthly_data

    db, key, today, valid, quality = snap
    base = today.replace(day=1)
    first = min(date(year, 1, 1), base - relativedelta(months=24))
    gaap = read(db, key, first, "gaap")
    cash = read(db, key, first, "cash")
    costs = {m: sum(D(r["cost"]) for r in x["rows"]) for m, x in gaap.items() if str(x["end"]) == str(bounds(m)[1])}
    paid = {m: cash_summary(x, {})["net"] for m, x in cash.items() if str(x["end"]) == str(bounds(m)[1])}
    for m, row in records(db, key, "close").items():
        costs[m] = D(str(row["payload"]["cost"]))
        paid[m] = D(str(row["payload"]["net"]))
    plan = records(db, key, "annual").get(str(year))
    budget = plan["payload"] if plan else {}
    growth = budget.get("growth", 0)
    history = monthly_data(db, key, today)
    benefits = {r["task_id"]: r["baseline"] - r["actual"] for r in history[-1]["entries"]}
    tasks = db.query("SELECT id,title,instance,annual,executed FROM savings_tasks WHERE scope=%s", (key,))
    windows = []
    for i in range(12):
        period = f"{year}-{i + 1:02d}"
        windows.append(
            dict(
                month=period,
                cost=costs.get(period),
                net=paid.get(period),
                resource=budget.get("costs", [None] * 12)[i],
                cash=budget.get("cashflow", [None] * 12)[i],
            )
        )
    from web.backend.services.finance_report import calendar

    scheduled = calendar(db, key, config, today)
    payments = payment_schedule(db, key)
    expiry = {}
    for r in db.query("SELECT day,details FROM billing_renewal_periods WHERE account_id=%s ORDER BY day", (key,)):
        for line in json.loads(r["details"]) if isinstance(r["details"], str) else r["details"]:
            if line.get("end"):
                k = line["product"], line["instance"]
                expiry[k] = max(expiry.get(k, ""), line["end"])
    for m in gaap.values():
        for r in m["rows"]:
            if r["item"] == "SubscriptionOrder" and r["instance"] and r["end"] and r["end"] != "None":
                k = r["product"], r["instance"]
                expiry[k] = max(expiry.get(k, ""), r["end"])
    end = today + relativedelta(years=1)
    dates = [dict(product=k[0], instance=k[1], day=d) for k, d in expiry.items() if str(today) <= d <= str(end)]
    for entry in (scheduled or {}).get("entries", []):
        dates = [r for r in dates if not (r["instance"] == entry["instance"] and r["product"].lower() == "ecs")]
        dates.append(dict(product="ECS", instance=entry["instance"], day=str(entry["expires"]), source="资源巡检"))
    from cloudlens.core.billing.closing import contract_versions
    from cloudlens.core.billing.ownership import changes

    from cloudlens.core.billing.expiry import merge

    dates, inventory_status = merge(db, key, dates, today, end)
    contracts = rules(db, config)
    version = db.query(
        "SELECT kind,subject,rev,actor,recorded FROM ops_versions WHERE scope=%s AND kind<>'guard' ORDER BY recorded DESC LIMIT 30",
        (key,),
    )
    return dict(
        today=today,
        latest=quality["latest"],
        periods=sorted({str(day)[:7] for day in valid}, reverse=True),
        year=year,
        annual=plan,
        months=windows,
        history=history,
        queue=p.prioritize(tasks, benefits),
        forecast=p.rolling(costs, today, growth),
        funds=p.rolling({m: v for m, v in paid.items() if v is not None}, today),
        payments=sorted(payments, key=lambda r: r["day"]),
        inventory=inventory_status,
        expiry=sorted(dates, key=lambda r: r["day"]),
        contracts=[
            dict(start=r.get("effective_from"), end=r.get("effective_to"), terms=len(r["rules"].get("price_terms", [])))
            for r in contracts
        ],
        audit=version,
        versions=contract_versions(db, config, today),
        ruleChanges=changes(db, key),
        archives=[
            r["subject"] for r in db.query("SELECT subject FROM ops_versions WHERE scope=%s AND kind='archive'", (key,))
        ],
        drafts=[
            r["subject"] for r in db.query("SELECT subject FROM ops_versions WHERE scope=%s AND kind='draft'", (key,))
        ],
        units=records(db, key, "units"),
        closed=[
            r["subject"] for r in db.query("SELECT subject FROM ops_versions WHERE scope=%s AND kind='close'", (key,))
        ],
    )


def pricing_lines(snap, period):
    db, key, today, valid, quality = snap
    start, end = bounds(period)
    parts = read(db, key, start, "parts").get(period, {}).get("rows", {})
    rows = db.query(
        """SELECT id AS bill_id,item,billing_date day, product_code product,instance_id instance,
        service_period period,service_period_unit unit,billing_item part,pretax_amount amount,
        raw_data->>'$.CommodityCode' code,raw_data->>'$.InstanceSpec' spec,
        CAST(raw_data->>'$.PretaxGrossAmount' AS DECIMAL(26,12)) gross
        FROM bill_items WHERE account_id=%s AND currency='CNY' AND billing_date BETWEEN %s AND %s
        AND item IN ('SubscriptionOrder','PayAsYouGoBill') AND pretax_amount>=0""",
        (key, str(start), str(end)),
    )
    details = read(db, key, start, "allparts").get(period, {}).get("rows", {})
    indexed = defaultdict(list)
    for day, lines in details.items():
        for x in lines:
            indexed[day, x["product"], x["instance"], x["code"], x["item"]].append(x)
    from collections import Counter

    def order_key(row):
        return row["day"], row["product"], row["instance"], row["code"], row["item"]

    counts = Counter(order_key(row) for row in rows)
    selected = []
    for row in rows:
        if date.fromisoformat(row["day"]) not in valid:
            continue
        detail = parts.get(row["day"], {}).get(row["instance"], {}).get("lines", []) if row["code"] == "vm" else []
        detail = indexed.get((row["day"], row["product"], row["instance"], row["code"], row["item"]), detail)
        if (
            detail
            and counts[order_key(row)] == 1
            and all(
                x.get("amount") is not None
                and x.get("gross") is not None
                and D(str(x["amount"])) >= 0
                and D(str(x["gross"])) >= 0
                for x in detail
            )
            and (
                sum(D(str(x["amount"])) for x in detail) == row["amount"]
                and sum(D(str(x["gross"])) for x in detail) == row["gross"]
            )
        ):
            selected.extend(
                {**row, **x, "part": x["billing_item"], "gross": D(str(x["gross"])), "amount": D(str(x["amount"]))}
                for x in detail
            )
        else:
            selected.append(row)
    return selected


def discount_subject(period, row):
    import hashlib

    evidence = json.dumps(row, default=str, sort_keys=True)
    return period + "-" + hashlib.sha256(evidence.encode()).hexdigest()


def contract_audit(snap, config, period):

    db, key = snap[:2]
    rows = p.audit(pricing_lines(snap, period), rules(db, config))
    decisions = records(db, key, "discount")
    for row in rows:
        if row["status"] != "review":
            continue
        subject = discount_subject(period, row)
        row.update(subject=subject, decision=decisions.get(subject))
    return rows


def balance(config):
    from cloudlens.core.bill_fetcher import BillFetcher
    from aliyunsdkbssopenapi.request.v20171214.QueryAccountBalanceRequest import QueryAccountBalanceRequest
    from cloudlens.core.billing.finance import number

    try:
        raw = json.loads(
            BillFetcher(config.access_key_id, config.access_key_secret).client.do_action_with_exception(
                QueryAccountBalanceRequest()
            )
        )
        if str(raw["Code"]) not in ("Success", "200") or raw["Data"]["Currency"] != "CNY":
            raise ValueError()
        return dict(cash=number(raw["Data"]["AvailableCashAmount"]), checked=datetime.now(TZ))
    except Exception:
        raise HTTPException(502, "无法读取人民币现金余额，请检查账务权限")


def insights(snap, period):
    from cloudlens.core.enterprise import decision

    db, key, today, valid, quality = snap
    start, last = bounds(period)
    end = min(last, quality["latest"] or today)
    if end < start:
        return dict(rows=[], model=None)
    prior = start - relativedelta(months=1)
    n = min(end.day, (start - prior).days)
    if any(first + timedelta(days=i) not in valid for first in (prior, start) for i in range(n)):
        return dict(rows=[], model=None)
    raw = db.query(
        """SELECT billing_date day,product_code product,instance_id instance,item,pretax_amount amount
        FROM bill_items WHERE account_id=%s AND currency='CNY' AND billing_date BETWEEN %s AND %s""",
        (key, str(end - timedelta(days=90)), str(end)),
    )
    daily = {d: D(0) for d in valid if end - timedelta(days=89) <= d <= end}
    rows = []
    for r in raw:
        d = date.fromisoformat(r["day"])
        if d in daily and r["item"] == "PayAsYouGoBill":
            daily[d] += r["amount"]
        if prior <= d and d.day <= n:
            rows.append(dict(**r, period=int(d >= start)))
    changes = p.explain_change(rows)
    links = db.query(
        "SELECT id,title,instance,executed FROM savings_tasks WHERE scope=%s AND executed IS NOT NULL", (key,)
    )
    for change in changes:
        change["actions"] = [
            x["title"]
            for x in links
            if x["instance"]
            and x["instance"] == change["instance"]
            and str(prior) <= str(x["executed"])[:10] <= str(end)
        ]
    model = decision(daily)
    if model:
        estimates = [
            decision({day: v for day, v in daily.items() if day <= end - timedelta(days=i)}) for i in range(1, 8)
        ]
        errors = [abs(r["delta"]) for r in estimates if r]
        model.update(tests=len(errors), mae=round(sum(errors) / len(errors), 2) if errors else None)
    orders = defaultdict(set)
    for row in rows:
        if row["period"] and row["item"] == "SubscriptionOrder" and row["instance"] and row["amount"] > 0:
            orders[row["day"]].add(row["instance"])
    batches = [dict(day=day, count=len(ids)) for day, ids in sorted(orders.items()) if len(ids) >= 3]
    return dict(rows=changes, days=n, model=model, through=end, batches=batches)


def export_statements(statements, fmt):
    from io import BytesIO

    out = BytesIO()
    rows = []
    for st in statements:
        period = st["period"]
        rows.extend(
            [
                [period, "总览", label, st[field]]
                for field, label in [
                    ("cost", "官方摊销" if st["official"] else "估算摊销"),
                    ("booked", "账单净额"),
                    ("net", "账户净扣款"),
                    ("invoiced", "税前已开票"),
                    ("unit_cost", "单位成本"),
                ]
            ]
        )
        for name, label in [("department", "部门入账"), ("project", "项目入账"), ("products", "产品入账")]:
            rows.extend(
                [period, label, r["name"], r["amount"]]
                for r in (st["products"] if name == "products" else st["allocation"][name])
            )
        if st.get("accrued_allocation"):
            for field, label in [("department", "部门摊销"), ("project", "项目摊销")]:
                rows.extend(
                    [period, label if st["official"] else label + "（估）", r["name"], r["amount"]]
                    for r in st["accrued_allocation"][field]
                )
        for field, actual, label in [("resource_limit", "cost", "成本"), ("payment_limit", "net", "付款")]:
            if st.get(field) is not None:
                rows.append([period, "年度预算", label + "预算（版本 " + str(st["budget_rev"]) + "）", st[field]])
                if st.get(actual) is not None:
                    rows.append([period, "年度预算", label + "剩余", D(str(st[field])) - D(str(st[actual]))])
        if st.get("through"):
            rows.append(
                [
                    period,
                    "覆盖",
                    f"{'已锁定' if st.get('locked') else '草稿'} · 截至 {st['through']} · {st['days']} 天",
                    None,
                ]
            )
            rows.append([period, "流水截止", st.get("cash_through") or "暂无", None])
        for check in st.get("checks", []):
            rows.append([period, check["name"], check["result"], check["gap"]])
        for invoice in st.get("invoices", []):
            rows.append([period, "税前发票", invoice["number"], invoice["amount"]])
    if len(statements) > 1:
        for field, label in [
            ("cost", "资源成本"),
            ("booked", "账单净额"),
            ("net", "账户净扣款"),
            ("invoiced", "税前开票"),
        ]:
            values = [st.get(field) for st in statements]
            known = all(v is not None for v in values)
            rows.append(
                [
                    "所列期间",
                    "合计",
                    label if known else label + "（缺数据）",
                    sum(D(str(v)) for v in values) if known else None,
                ]
            )
    rows.insert(0, ["账期", "口径", "项目", "人民币（元）"])
    if fmt == "xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Font

        wb = Workbook()
        sheet = wb.active
        sheet.title = "资源成本与付款"
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                cell = sheet.cell(i + 1, j + 1)
                if j == 3 and i and value is not None:
                    cell.value = float(value)
                    cell.number_format = "#,##0.0000"
                else:
                    cell.value = str(value) if value is not None else "—"
                    cell.data_type = "s"
                if not i:
                    cell.font = Font(bold=True)
        for col, width in zip("ABCD", [16, 22, 55, 22]):
            sheet.column_dimensions[col].width = width
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        summary = wb.create_sheet("执行汇总")
        summary.append(
            ["月份", "数据口径", "成本预算", "摊销成本", "账单净额", "付款预算", "净扣款", "税前发票", "流水截止"]
        )
        fields = ["resource_limit", "cost", "booked", "payment_limit", "net", "invoiced"]

        def amount(v):
            return None if v is None else float(v)

        for st in statements:
            summary.append(
                [
                    st["period"],
                    "官方" if st["official"] else "估算",
                    *[amount(st.get(f)) for f in fields],
                    st.get("cash_through") or "缺失",
                ]
            )

        def full_sum(field):
            if all(st.get(field) is not None for st in statements):
                return float(sum(D(str(st[field])) for st in statements))

        summary.append(["合计", "缺数留空", *[full_sum(f) for f in fields]])
        from openpyxl.styles import PatternFill

        for target in (sheet, summary):
            for cell in target[1]:
                cell.font = Font(color="FFFFFF", bold=True)
                cell.fill = PatternFill("solid", fgColor="193451")
        for col in "ABCDEFGHI":
            summary.column_dimensions[col].width = 19
        for row in summary.iter_rows(min_row=2, min_col=3, max_col=8):
            for cell in row:
                cell.number_format = "#,##0.00;[Red](#,##0.00);0.00"
        for cell in summary[summary.max_row]:
            cell.font = Font(bold=True)
            cell.fill = PatternFill("solid", fgColor="E3F2F0")
        summary.freeze_panes = "C2"
        wb.save(out)
    else:
        from web.backend.services.finance_pdf import render

        render(out, rows, statements)
    return out.getvalue()


def prepare_month(config):
    """Publish the first complete month-end draft, never replace a close or a prior draft."""
    snap = context(config)
    db, key, today, valid, _ = snap
    end = today.replace(day=1) - timedelta(days=1)
    period = str(end)[:7]
    if end not in valid or db.query_one(
        """SELECT rev FROM ops_versions WHERE scope=%s
            AND kind IN ('draft','close') AND subject=%s LIMIT 1""",
        (key, period),
    ):
        return
    data = statement(snap, config, period)
    if data["complete"] and data["official"] and data["net"] is not None and data["cash_through"] == str(end):
        put(db, key, "draft", period, 0, data, "scheduler")


def draft(snap, period):
    bounds(period)
    db, key = snap[:2]
    saved = db.query_one(
        "SELECT payload FROM ops_versions WHERE scope=%s AND kind='draft' AND subject=%s", (key, period)
    )
    if not saved:
        raise HTTPException(404, "暂无自动月报")
    return json.loads(saved["payload"]) if isinstance(saved["payload"], str) else saved["payload"]


def daily_drivers(snap, day):
    """Compare verified billed amounts only. Require an exact local renewal match."""
    from cloudlens.core.billing.renewal_cause import match

    db, key, _, valid, _ = snap
    prior = day - timedelta(days=1)
    if day not in valid or prior not in valid:
        raise HTTPException(422, "当日或前一天的账单尚未核对，无法归因")
    rows = db.query(
        """SELECT billing_date day,product_code product,instance_id instance,item,
        subscription_type subscription,pretax_amount amount FROM bill_items
        WHERE account_id=%s AND billing_date BETWEEN %s AND %s AND currency='CNY'""",
        (key, str(prior), str(day)),
    )
    bills = []
    previous_orders = D(0)
    delta = D(0)
    for r in rows:
        current = str(r["day"]) == str(day)
        r["period"] = int(current)
        delta += r["amount"] if current else -r["amount"]
        if r["item"] == "SubscriptionOrder" and r["amount"] > 0:
            if not current:
                previous_orders += r["amount"]
            elif r["subscription"] == "Subscription":
                bills.append(r)
    saved = db.query_one("SELECT details FROM billing_renewal_periods WHERE account_id=%s AND day=%s", (key, str(day)))
    details = saved["details"] if saved else []
    finding = match(bills, json.loads(details) if isinstance(details, str) else details)
    main = finding and delta > 0 and finding["amount"] - previous_orders >= delta / 2
    advice = []
    if finding:
        advice.append(("上涨主因 · " if main else "同期发生 · ") + finding["summary"])
        advice.append("按服务期查看摊销，再对照付款流水。续订金额不代表持续新增成本。")
    elif bills:
        advice.append(f"当日有 {len(bills)} 笔正向订购，缺少唯一匹配的续订证据。请核对主订单和服务期。")
    changes = p.explain_change(rows)
    if any(r["item"] == "PayAsYouGoBill" and r["delta"] > 0 for r in changes[:5]):
        advice.append("对照下列按量实例的计费用量与单价，先区分流量增长和折扣变化。")
    return dict(day=day, delta=delta, advice=advice, rows=changes[:5])


def archive_id(start, size):
    return str(start.year) if size == 12 else f"{start.year}-Q{(start.month - 1) // 3 + 1}"


def prepare_archives(config):
    """Close completed calendar periods only after all official months are available."""
    snap = context(config)
    db, key, today = snap[:3]
    cache = {}
    first_year = today.year - 1
    quarter = today.replace(month=((today.month - 1) // 3) * 3 + 1, day=1)
    candidates = [(3, quarter - relativedelta(months=3 * i)) for i in range(1, 9)]
    candidates.append((12, date(first_year, 1, 1)))
    for size, first in candidates:
        if first.year < first_year:
            continue
        subject = archive_id(first, size)
        if db.query_one(
            "SELECT rev FROM ops_versions WHERE scope=%s AND kind='archive' AND subject=%s", (key, subject)
        ):
            continue
        periods = [str(first + relativedelta(months=i))[:7] for i in range(size)]
        data = []
        for period in periods:
            if bounds(period)[1] not in snap[3]:
                break
            if period not in cache:
                cache[period] = statement(snap, config, period)
            st = cache[period]
            if not (
                st["complete"]
                and st["official"]
                and st["net"] is not None
                and st["cash_through"] == str(bounds(period)[1])
            ):
                break
            data.append(st)
        if len(data) == size:
            put(db, key, "archive", subject, 0, dict(months=data), "scheduler")


def payment_schedule(db, key):
    """Confirmed plans remain visible when the latest resource scan is unavailable."""
    active = records(db, key, "payment")
    plans = [
        dict(**r["payload"], rev=r["rev"], id=subject) for subject, r in active.items() if not r["payload"].get("void")
    ]
    overrides = {(p["instance"], p["day"]) for p in plans if p["product"].strip().lower() == "ecs"}
    for r in db.query("SELECT instance,pay_day,amount FROM finance_plans WHERE scope=%s", (key,)):
        if (r["instance"], str(r["pay_day"])) not in overrides:
            plans.append(dict(product="ECS", day=str(r["pay_day"]), instance=r["instance"], amount=r["amount"]))
    return sorted(plans, key=lambda r: r["day"])


def funding_warning(plans, today, cash):
    due = defaultdict(D)
    for plan in plans:
        if str(today) <= str(plan["day"]) <= str(today + relativedelta(years=1)):
            due[str(plan["day"])] += D(str(plan["amount"]))
    remaining = D(str(cash))
    days = []
    for day in sorted(due):
        remaining -= due[day]
        days.append(dict(day=day, total=due[day], remaining=remaining))
    return dict(days=days, first=next((r for r in days if r["remaining"] < 0), None), shortfall=max(D(0), -remaining))
