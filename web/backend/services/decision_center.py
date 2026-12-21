"""Local decision support. Resolve every turn from scoped records, never from prior answers."""

import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal as D
from typing import Literal

from dateutil.relativedelta import relativedelta
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from web.backend.services import operations as ops


class Context(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day: date | None = None
    months: int = Field(default=1, ge=1, le=12)
    product: str = Field(default="", max_length=80)
    instance: str = Field(default="", max_length=255)
    mode: Literal["cost", "cause", "plan", "contract", "report"] = "cost"
    daily: bool = False
    target: D = Field(default=D(20), gt=0, le=100)
    growth: D = Field(default=D(0), ge=-30, le=30)
    adjustment: D = Field(default=D(0), ge=-100000000, le=100000000)


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=300)
    context: Context = Field(default_factory=Context)


def parse(body, latest):
    q = body.question.lower().replace(" ", "")
    c = body.context.model_copy()
    c.day = c.day or latest
    if not 2000 <= c.day.year <= 2100:
        raise HTTPException(422, "请输入 2000 至 2100 年的日期")
    stamp = re.search(r"(?<![a-z0-9-])(?:(20\d\d)[年/-])?(\d{1,2})(?:月|[-/])(?:(\d{1,2})[日号]?)?", q)
    month_only = re.search(r"(20\d\d)-(\d{2})(?![-\d])", q)
    try:
        if stamp:
            y, m, d = stamp.groups()
            c.day = date(int(y or c.day.year), int(m), int(d or 1))
            c.daily = bool(d)
            c.months = 1
        elif month_only:
            c.day = date.fromisoformat(month_only[0] + "-01")
            c.daily = False
            c.months = 1
        elif "上月" in q or "上个月" in q:
            c.day = c.day.replace(day=1) - timedelta(days=1)
            c.daily = False
            c.months = 1
        elif re.search("本月|最近|最新", q):
            c.day = latest
            c.daily = False
            c.months = 1
    except ValueError:
        raise HTTPException(422, "日期无效")
    if "半年" in q or "六个月" in q:
        c.months = 6
        c.daily = False
    if "整月" in q or "当月" in q:
        c.daily = False
    if re.search("全部产品|所有产品|全部资源|所有实例|全账号", q):
        c.product = c.instance = ""
    product = re.search(r"产品[=:：]\s*([\w.-]+)", body.question, re.ASCII) or re.search(
        r"(?<![a-z0-9-])(ecs|rds|oss|slb|redis|cdn|vpc|eip)(?![a-z0-9-])", q
    )
    if product:
        c.product = product[1].lower()
        c.instance = ""
    instance = re.search(r"实例[=:：]\s*([^\s，。？]+)", body.question) or re.search(
        r"((?:i|rm|r|d|lb)-[A-Za-z0-9-]+)", body.question
    )
    if instance:
        c.instance = instance[1]
    if re.search("经营|管理报告|管理层", q):
        c.mode = "report"
    elif re.search("合同|折扣|履约|续签|谈判", q):
        c.mode = "contract"
    elif re.search("降本|预测|节省|降[低幅]|月增长|资源调整", q):
        c.mode = "plan"
    elif re.search("异常|根因|续订|为什么|上涨|波动|涨了|导致|贡献", q):
        c.mode = "cause"
    elif re.search("费用|账单|预算|成本|付款|资源|入账", q):
        c.mode = "cost"
    elif not (
        product
        or instance
        or stamp
        or month_only
        or re.search("实例|明细|证据|上月|上个月|当月|本月|最近|产品|整月|半年", q)
    ):
        raise HTTPException(422, "请询问账单、预算、异常、降本预测、合同或经营报告")
    if c.mode == "plan":
        for field, pattern in [
            ("target", r"(?:降本|降低|目标)([0-9.]+)[%％]"),
            ("growth", r"(?:月增长|月增速|增长)(-?[0-9.]+)[%％]"),
            ("adjustment", r"资源调整([+-]?[0-9.]+)"),
        ]:
            value = re.search(pattern, q)
            if value:
                try:
                    c = Context.model_validate({**c.model_dump(), field: value[1]})
                except ValueError:
                    raise HTTPException(422, "降本目标范围 (0,100]%，月增长范围 ±30%，月度资源调整限 ±1 亿元")
        c.day = latest
        c.months = 1
        c.daily = False
        c.product = c.instance = ""
    return c


def section(name, rows):
    return dict(name=name, rows=rows)


def yuan(value):
    return "暂无数据" if value is None else f"¥{D(str(value)):,.2f}"


def window(c):
    if c.daily:
        return c.day, c.day
    return c.day.replace(day=1) - relativedelta(months=c.months - 1), ops.bounds(str(c.day)[:7])[1]


def bills(snap, start, end):
    db, key, _, valid, _ = snap
    rows = db.query(
        """SELECT id,billing_date day,product_code product,product_name name,instance_id instance,item,
    subscription_type subscription, billing_item part,pricing_unit unit,`usage` qty,pretax_amount amount,
    raw_data->>'$.InstanceSpec' spec, raw_data->>'$.PretaxGrossAmount' gross
    FROM bill_items WHERE account_id=%s AND currency='CNY'
    AND billing_date BETWEEN %s AND %s ORDER BY billing_date,id""",
        (key, str(start), str(end)),
    )
    return [r for r in rows if date.fromisoformat(str(r["day"])) in valid]


def matches(c, r):
    return (not c.product or (r["product"] or "").lower() == c.product.lower()) and (
        not c.instance or r["instance"] == c.instance
    )


def ledger(rows):
    return section(
        "已核对账单原始行 · 人民币",
        [
            {
                "日期": r["day"],
                "产品": r["product"],
                "实例": r["instance"],
                "类型": r["item"],
                "计费项": r["part"],
                "税前入账": yuan(r["amount"]),
                "账单行 ID": str(r["id"]),
            }
            for r in rows
        ],
    )


def overview(snap, cfg, c, rows, privileged):
    start, end = window(c)
    count = sum(start <= day <= end for day in snap[3])
    groups = defaultdict(D)
    for r in rows:
        groups[r["product"], r["name"], r["instance"]] += r["amount"]
    ranked = sorted(groups.items(), key=lambda x: -x[1])
    table = [{"产品代码": k[0], "名称": k[1], "实例": k[2], "税前入账": yuan(v)} for k, v in ranked]
    notes = [
        f"已核对 {count} 天，筛选范围内税前入账 {yuan(sum(groups.values()))}。" if rows else "没有匹配的已核对账单行。",
        "入账金额包含订购和退款，不能直接当作月度消耗或现金付款。",
    ]
    sections = [section("产品与实例 · 按入账金额排序", table)]
    if privileged:
        periods = sorted({str(d)[:7] for d in snap[3] if start <= d <= end})
        stats = []
        statements = []
        for period in periods:
            st = ops.statement(snap, cfg, period)
            statements.append(st)
            stats.append(
                {
                    "月份": period,
                    "完整月": "是" if st["complete"] else "否",
                    "入账": yuan(st["booked"]),
                    "服务期成本": yuan(st["cost"]),
                    "成本来源": "官方摊销" if st["official"] else "估算",
                    "成本截至": st.get("gaap_through") or st["through"],
                    "成本预算": yuan(st["resource_limit"]),
                    "预算版本": st["budget_rev"] or "未设置",
                    "资金净额": yuan(st["net"]),
                    "流水截至": st.get("cash_through"),
                    "付款预算": yuan(st["payment_limit"]),
                }
            )
        sections.append(section("全账号月度报表与年度预算 · 不随实例或日筛选", stats))
        if c.mode in ("contract", "report"):
            summary, evidence = contract_sections(snap, cfg, c, periods)
            notes += summary
            sections = evidence + sections
        if c.mode == "report":
            summary, report = management(snap, statements)
            notes = summary + notes
            sections.insert(0, report)
    sections.append(ledger(rows))
    return notes, sections


def answer(snap, cfg, body, privileged):
    latest = max(snap[3])
    c = parse(body, latest)
    if not privileged and (c.mode in ("contract", "report", "plan") or re.search("预算|付款", body.question)):
        raise HTTPException(403, "需要组织审计权限")
    start, end = window(c)
    if not any(start <= d <= end for d in snap[3]):
        raise HTTPException(422, "所选期间没有已核对账单")
    if c.mode == "plan":
        notes, sections = plan(snap, cfg, c)
        return dict(context=c, latest=latest, start=start, end=latest, notes=notes, sections=sections)
    rows = [r for r in bills(snap, start, end) if matches(c, r)]
    if c.mode == "cause":
        notes, sections = diagnose(snap, c, rows)
        if c.months > 1:
            trend, grouped = product_trend(rows, snap[3], start, end)
            notes.insert(0, trend)
            sections.insert(0, grouped)
    else:
        notes, sections = overview(snap, cfg, c, rows, privileged)
    return dict(context=c, latest=latest, start=start, end=min(end, latest), notes=notes, sections=sections)


def decompose(before, after):
    """Bridge volume, list price and net-to-list ratio in this order."""
    if not before or not after:
        return ("账单新增" if after else "账单消失") + " · 待核实资源状态"
    rows = before + after
    specs = [{r["spec"] for r in part if r["spec"] not in (None, "", "null")} for part in (before, after)]
    if all(specs) and specs[0] != specs[1]:
        return "实例规格变化 · " + " / ".join(",".join(sorted(x)) for x in specs)
    if rows[0]["item"] != "PayAsYouGoBill":
        return "订购或调整"
    if not rows[0]["part"] or not rows[0]["unit"] or not rows[0]["instance"] or any(len(x) > 1 for x in specs):
        return "计量口径不足，无法拆分"
    try:

        def values(part):
            qty = [D(str(r["qty"])) for r in part]
            gross = [D(str(r["gross"])) for r in part]
            if min(qty + gross) <= 0 or any(r["amount"] < 0 for r in part):
                raise ValueError
            return sum(qty), sum(gross) / sum(qty), sum(r["amount"] for r in part) / sum(gross)

        q0, p0, k0 = values(before)
        q1, p1, k1 = values(after)
    except (ArithmeticError, ValueError):
        return "用量或原价不足，无法拆分"
    return (
        f"用量 {yuan((q1 - q0) * p0 * k0)} · 原价单价 {yuan(q1 * (p1 - p0) * k0)}"
        f" · 有效折扣 {yuan(q1 * p1 * (k1 - k0))}"
    )


def diagnose(snap, c, rows):
    import json

    from cloudlens.core.billing.renewal_cause import match

    db, key, _, valid, _ = snap
    start, end = window(c)
    previous = start - timedelta(days=1)
    if previous in valid:
        rows = [r for r in bills(snap, previous, previous) if matches(c, r)] + rows
    totals = defaultdict(D)
    for r in rows:
        totals[date.fromisoformat(str(r["day"]))] += r["amount"]
    changes = {
        d: totals[d] - totals[d - timedelta(days=1)]
        for d in valid
        if start <= d <= end and d - timedelta(days=1) in valid
    }
    if not rows:
        raise HTTPException(422, "未找到所选实例或产品的账单")
    if not changes:
        raise HTTPException(422, "缺少相邻两日已核对账单，无法归因")
    day = max(changes, key=lambda d: (changes[d], d))
    if changes[day] <= 0:
        day = min(changes, key=changes.get)
    prior = day - timedelta(days=1)
    pair = [r for r in rows if str(r["day"]) in (str(prior), str(day))]
    orders = [
        r
        for r in pair
        if str(r["day"]) == str(day)
        and r["item"] == "SubscriptionOrder"
        and r["subscription"] == "Subscription"
        and r["amount"] > 0
    ]
    saved = db.query_one("SELECT details FROM billing_renewal_periods WHERE account_id=%s AND day=%s", (key, str(day)))
    details = saved["details"] if saved else []
    finding = match(orders, json.loads(details) if isinstance(details, str) else details)
    groups = defaultdict(lambda: [[], []])
    for r in pair:
        groups[r["product"], r["instance"], r["item"], r["part"], r["unit"]][int(str(r["day"]) == str(day))].append(r)
    notes = [
        f"{'区间最大单日上涨' if len(changes) > 1 and changes[day] > 0 else '单日分析'}"
        f" · {day} 对比 {prior}，税前入账变化 {yuan(changes[day])}。"
    ]
    sections = []
    matched = set()
    if finding:
        old = sum(
            r["amount"]
            for r in pair
            if str(r["day"]) == str(prior) and r["item"] == "SubscriptionOrder" and r["amount"] > 0
        )
        main = changes[day] > 0 and finding["amount"] - old >= changes[day] / 2
        notes.extend(
            [
                ("上涨主因 · " if main else "同期发生 · ") + finding["summary"],
                "续订集中入账，需按服务期评估月成本，再对照资金流水核实付款。",
            ]
        )
        matched = {(x["product"], x["instance"], D(str(x["amount"]))) for x in finding["lines"]}
        sections.append(
            section(
                "已付款续订子订单",
                [
                    {
                        "产品": x["product"],
                        "实例": x["instance"],
                        "税前金额": yuan(x["amount"]),
                        "支付时间": x["paid"],
                        "服务开始": x["start"],
                        "服务结束": x["end"],
                    }
                    for x in finding["lines"]
                ],
            )
        )
    if len(orders) > len(matched):
        notes.append(f"另有 {len(orders) - len(matched)} 条订购缺少唯一续订证据。")
    diffs = []
    for (p, i, item, part, unit), (before, after) in groups.items():
        a, b = [sum((r["amount"] for r in side), D(0)) for side in (before, after)]
        if a == b:
            continue
        if item == "Refund":
            reason = "退款"
        elif item == "SubscriptionOrder":
            reason = "含已核对续订" if any((p, i, r["amount"]) in matched for r in after) else "订购变动 · 类型待查"
        else:
            reason = decompose(before, after)
        diffs.append(
            (
                b - a,
                {
                    "产品": p,
                    "实例": i,
                    "变化": yuan(b - a),
                    "依据": reason,
                    "计费项": part,
                    "单位": unit,
                    "前日": yuan(a),
                    "当日": yuan(b),
                },
            )
        )
    diffs.sort(key=lambda item: -abs(item[0]))
    notes.append("按用量、原价单价、有效折扣依次拆分。折扣变化需再查合同，账单出现或消失不能证明资源创建或释放。")
    return notes, sections + [section("实例变化归因", [r for _, r in diffs]), ledger(pair)]


def portfolio(tasks, target):
    """Select at most one unexecuted alternative per identified resource."""
    selected = set()
    saved = D(0)
    result = []
    blocked = {x["instance"] for x in tasks if x["executed"] or x.get("step") in ("execute", "post", "fail")}
    for r in sorted(tasks, key=lambda x: (-x["annual"], x["id"])):
        key = (r["instance"] or "").strip()
        if not key or r["annual"] <= 0:
            reason = "实例或金额不足"
        elif r.get("step") in ("reject", "rollback"):
            reason = "已驳回或回滚"
        elif key in blocked:
            reason = "已有执行记录，需重新核实"
        elif key in selected:
            reason = "同实例互斥"
        elif saved >= target:
            reason = "备选"
        else:
            reason = "纳入评估"
            saved += r["annual"]
            selected.add(key)
        result.append(
            {
                "处理": reason,
                "实例": key,
                "方案": r["title"],
                "月省估计": yuan(r["annual"] / 12),
                "年省估计": yuan(r["annual"]),
                "依据": r["id"],
            }
        )
    return saved, result


def load_tasks(db, key, cfg):
    from cloudlens.core.cache import CacheManager
    from cloudlens.core.framework_contract import SavingsOpportunityScanner
    from cloudlens.core.services.utilization import cache_type

    tasks = db.query(
        """SELECT id,title,instance,annual,executed,
    (SELECT step FROM savings_flow f WHERE f.scope=t.scope AND f.task_id=t.id ORDER BY revision DESC LIMIT 1) step
    FROM savings_tasks t WHERE scope=%s""",
        (key,),
    )
    fleet = CacheManager(ttl_seconds=86400).get(resource_type=cache_type(cfg), account_name=cfg.name)
    if fleet and not fleet.get("failed_regions") and fleet.get("items"):
        for x in SavingsOpportunityScanner().sizing_opportunities(key, fleet["items"]):
            tasks.append(
                dict(
                    instance=x["evidence"]["instance_id"],
                    title=x["title"] + " " + x["description"],
                    annual=D(str(x["annual_savings"])),
                    executed=None,
                    id=x["id"],
                )
            )
    return tasks


def forecast(history, today, c):
    from calendar import monthrange
    from statistics import median

    from cloudlens.core.billing.planning import money

    # Only the latest observed resource set persists. New resources use their own available history.
    def baseline(past):
        recent = past[-3:]
        return sum((median([h[k] for _, h in recent if k in h]) for k in recent[-1][1]), D(0))

    def days(d):
        return monthrange(d.year, d.month)[1]

    checks = []
    error = total = D(0)
    for i in range(max(3, len(history) - 6), len(history)):
        d, h = history[i]
        predicted = baseline(history[:i]) * days(d)
        actual = sum(h.values()) * days(d)
        error += abs(predicted - actual)
        total += abs(actual)
        checks.append(
            {
                "月份": str(d)[:7],
                "历史预测": yuan(predicted),
                "实际摊销": yuan(actual),
                "绝对误差": yuan(abs(predicted - actual)),
            }
        )
    rate = baseline(history)
    months = []
    for n in range(1, 13):
        d = today.replace(day=1) + relativedelta(months=n)
        value = rate * days(d) * (1 + c.growth / 100) ** n + c.adjustment
        months.append((str(d)[:7], money(max(0, value))))
    return months, checks, money(error * 100 / total) if total else None


def plan(snap, cfg, c):
    db, key, today, valid, _ = snap
    start = today.replace(day=1)
    data = ops.read(db, key, start - relativedelta(months=12), "gaap")
    history = []
    for n in range(1, 13):
        d = start - relativedelta(months=n)
        last = ops.bounds(str(d)[:7])[1]
        entry = data.get(str(d)[:7])
        if (
            not entry
            or str(entry["end"]) != str(last)
            or not entry["rows"]
            or any(d + timedelta(days=i) not in valid for i in range(last.day))
        ):
            break
        active = defaultdict(D)
        for r in entry["rows"]:
            active[r["product"], r["instance"]] += D(str(r["cost"])) / last.day
        history.insert(0, (d, active))
    if len(history) < 3:
        return [f"仅有 {len(history)} 个连续完整月，需要至少 3 个月的官方摊销与已核对账单。"], []
    months, checks, error = forecast(history, today, c)
    annual = sum(v for _, v in months)
    target = annual * c.target / 100
    saved, options = portfolio(load_tasks(db, key, cfg), target)
    change = len(set(history[-1][1]) - set(history[-2][1]))
    lost = len(set(history[-2][1]) - set(history[-1][1]))
    notes = [
        f"未来 12 个月预计服务期成本 {yuan(annual)}，目标降本 {c.target}%（{yuan(target)}）。"
        f"方案预计年省 {yuan(saved)}，尚差 {yuan(max(0, target - saved))}。",
        f"截至 {str(history[-1][0])[:7]}，共 {len(history)} 个完整月。"
        f"按上月在账产品和实例组合（新增 {change}、消失 {lost}）近三个月日均成本中位数预测，"
        f"业务月增长 {c.growth}%，每月资源净调整 {yuan(c.adjustment)}。",
        "候选来自已登记任务与可验证降配扫描，同实例只取年省最高项。实施前须复核业务风险与可用性，未计入已实现收益。",
        f"基准逐月回测 {len(checks)} 期，加权绝对百分比误差 {error}%，不含未来情景假设。"
        if error is not None
        else "没有足够样本计算回测误差。",
    ]
    if not options:
        notes.append("暂无可靠候选，请先登记实例优化任务或补齐监控和报价。")
    return notes, [
        section("目标降本方案", options),
        section(
            "成本预测",
            [
                {"月份": m, "预计服务期成本": yuan(v), "累计": yuan(sum(x for _, x in months[: i + 1]))}
                for i, (m, v) in enumerate(months)
            ],
        ),
        section("按时间顺序回测", checks),
    ]


def contract_sections(snap, cfg, c, periods):
    from web.backend.services.finance_report import contract_basis

    contracts, version = contract_basis(snap[0], cfg)
    decisions = ops.records(*snap[:2], "discount")
    totals = defaultdict(D)
    negotiable = defaultdict(D)
    hits = set()
    table = []
    counts = defaultdict(int)
    labels = {
        "pending": "待复核",
        "confirmed": "已确认",
        "refunded": "已退款",
        "excluded": "已排除",
        "scope": "范围待核",
        "outside": "无匹配条款",
        "within": "未超价",
    }
    for period in periods:
        lines = ops.pricing_lines(snap, period)
        states = {}

        def group(r):
            return tuple(r[k] for k in ("product", "code", "instance", "part", "rate", "reason"))

        for r in ops.p.audit(lines, contracts):
            if r["status"] == "review":
                subject = ops.discount_subject(period, r)
                states[group(r)] = decisions.get(subject, {}).get("payload", {}).get("state", "pending")
        for r in lines:
            if not matches(c, r) or c.daily and str(c.day) != r["day"]:
                continue
            refs = set()
            status, rate, reason = ops.p._match(r, contracts, refs)
            hits.update(refs)
            diff = None
            if status == "review":
                status = states[group(dict(r, rate=rate, reason=reason))]
                diff = r["amount"] - rate * r["gross"]
                totals[status] += diff
            if status in ("within", "pending", "confirmed"):
                negotiable[r["code"], r["part"]] += r["amount"]
            counts[status] += 1
            table.append(
                (
                    list(labels).index(status),
                    -(diff or 0),
                    {
                        "状态": labels[status],
                        "日期": r["day"],
                        "产品": r["product"],
                        "实例": r["instance"],
                        "计费项": r["part"],
                        "原价": yuan(r["gross"]),
                        "税前入账": yuan(r["amount"]),
                        "合同应付比例": f"{rate * 100:g}%" if rate else "—",
                        "超价差额": yuan(diff) if diff else "—",
                        "依据": reason,
                        "条款": ", ".join(f"C{i}.{j}" for i, j in sorted(refs)) or "—",
                        "账单行 ID": str(r["bill_id"]),
                    },
                )
            )
    table.sort(key=lambda x: x[:2])
    terms = []
    for i, j in sorted(hits):
        contract = contracts[i - 1]
        rules = contract["rules"]
        t = rules["price_terms"][j - 1]
        terms.append(
            {
                "条款": f"C{i}.{j}",
                "合同或巡检版本": contract.get("id") or version["version"],
                "商品": t["code"],
                "计费项": t["target"],
                "应付比例": f"{D(str(t['payable'])) * 100:g}%",
                "生效": max(str(contract.get("effective_from") or ""), str(rules.get("pricing_from") or "")),
                "到期": contract.get("effective_to"),
                "期限": t.get("duration"),
                "规格族": "、".join(t.get("families") or []) or "不限",
            }
        )
    notes = [
        f"合同核对 {len(table)} 行，待复核差额 {yuan(totals['pending'])}，已确认 {yuan(totals['confirmed'])}，"
        f"已退款 {yuan(totals['refunded'])}。仅含非负订购和按量账单。",
        f"范围待核 {counts['scope']} 行，无匹配条款 {counts['outside']} 行。"
        f"条款编号按当前合同及解析顺序生成，复杂条款需人工核对。",
    ]
    if totals["pending"] or totals["confirmed"]:
        notes.append("续签前先按条款、账单行与服务商逐笔核实差额，单独跟进退款。")
    if negotiable:
        (code, part), amount = max(negotiable.items(), key=lambda kv: kv[1])
        notes.append(
            f"续签建议优先协商 {code} · {part or '整单'} 的应付比例和阶梯价，匹配条款的入账规模 {yuan(amount)}。"
        )
    elif table:
        notes.append("续签前优先补齐商品范围和计费项明细，暂不估算谈判收益。")
    return notes, [section("合同核对与履约差异", [r for _, _, r in table]), section("适用及冲突条款", terms)]


def management(snap, statements):
    from web.backend.api.v1.savings_tasks import monthly_data

    savings = {row["month"]: row for row in monthly_data(*snap[:3])}
    out = []
    for st in statements:
        month = st["period"]
        value = D(str(st["cost"]))
        budget = st["resource_limit"]
        pct = f"{100 * value / D(str(budget)):.1f}%" if budget and D(str(budget)) > 0 else "—"
        row = savings.get(month, {})
        out.append(
            {
                "月份": month,
                "服务期成本": yuan(value),
                "资源预算执行": pct,
                "资金净额": yuan(st["net"]),
                "登记优化净收益": yuan(row.get("net")),
                "已锁账": "是" if st["locked"] else "否",
                "完整月": "是" if st["complete"] else "否",
            }
        )
    latest = out[-1]
    return [
        f"经营摘要 · 全账号 {latest['月份']} 服务期成本 {latest['服务期成本']}，预算执行 {latest['资源预算执行']}，"
        f"资金净额 {latest['资金净额']}。登记优化净收益与合同差额分列。"
    ], section("经营管理月报 · 全账号", out)


def product_trend(rows, valid, start, end):
    """Only compare matching verified calendar days in the two endpoint months."""
    first, last = str(start)[:7], str(end)[:7]
    common = {d.day for d in valid if str(d)[:7] == first} & {d.day for d in valid if str(d)[:7] == last}
    if not common:
        return "首尾月缺少同日可比数据。", section("产品入账变化", [])
    groups = defaultdict(lambda: [D(0), D(0)])
    for row in rows:
        day = date.fromisoformat(str(row["day"]))
        if day.day in common and str(day)[:7] in (first, last):
            groups[row["product"]][int(str(day)[:7] == last)] += row["amount"]
    ranked = sorted(groups.items(), key=lambda item: -abs(item[1][1] - item[1][0]))
    result = [{"产品": k, first: yuan(a), last: yuan(b), "入账变化": yuan(b - a)} for k, (a, b) in ranked]
    total = sum(b - a for a, b in groups.values())
    return f"{last} 对比 {first} 的 {len(common)} 个相同日号，入账变化 {yuan(total)}。单日波动另列。", section(
        "产品入账变化", result
    )
