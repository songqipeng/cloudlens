"""Reconciliation of locally verified CNY bills with independent payment evidence."""

from collections import Counter, defaultdict
from decimal import Decimal as D
from datetime import date
import json
from .finance import fingerprint


def reconcile(bills, orders, ledger, booked, invoiced, through, purchases=()):
    def identity(day, product, instance, amount):
        return str(day), product, instance, D(str(amount))

    charges = Counter(
        identity(b["billing_date"], b["product_code"], b["instance_id"], b["amount"])
        for b in bills
        if b["item"] == "SubscriptionOrder" and b["amount"] > 0
    )
    counts = Counter(identity(day, r["product"], r["instance"], r["amount"]) for day, r in orders)
    buys = Counter(identity(r["day"], r["product"], r["instance"], r["amount"]) for r in purchases)
    ids = Counter(r["sub"] for _, r in orders)
    parents = defaultdict(D)
    linked = set()
    for day, r in orders:
        key = identity(day, r["product"], r["instance"], r["amount"])
        # Aggregate complete parent amounts, even if a child is ambiguous on the bill.
        parents[fingerprint(r["parent"])] += key[-1]
        if not buys[key] and counts[key] == charges[key] == ids[r["sub"]] == 1:
            linked.add(key)
    renewals = len(linked)
    for k, n in buys.items():
        if n == charges[k] == 1 and not counts[k]:
            linked.add(k)
    expenses = defaultdict(D)
    for r in (ledger or {}).get("rows", []):
        if r["kind"] == "expense":
            expenses[r["record"]] += D(str(r["amount"]))
    aligned = bool(ledger and str(ledger["end"]) == str(through))
    checks = [
        dict(
            name="续订子单与订购账单",
            result=f"唯一匹配 {renewals}/{len(orders)} 笔 · 正向订购账单 {sum(charges.values())} 行"
            if orders
            else "无续订订单证据",
            gap=None,
        ),
        dict(
            name="续订主单与支出流水",
            result=(
                f"同号同额 {sum(expenses.get(k) == v for k, v in parents.items())}/{len(parents)} 笔"
                if parents
                else "无续订主单"
            )
            if aligned
            else "流水缺失或截止日不同",
            gap=None,
        ),
        dict(
            name="账单净额减税前发票",
            result="待登记" if invoiced is None else ("金额一致" if booked == invoiced else "需核对开票范围及跨月差异"),
            gap=None if invoiced is None else booked - invoiced,
        ),
    ]
    if purchases:
        checks.append(
            dict(name="新购升级与订购账单", result=f"唯一匹配 {len(linked) - renewals}/{len(purchases)} 笔", gap=None)
        )
        refs = [r.get("record") for r in purchases]
        usable = Counter(refs)
        matched = sum(
            bool(r.get("record")) and usable[r["record"]] == 1 and expenses.get(r["record"]) == D(str(r["amount"]))
            for r in purchases
        )
        checks.append(
            dict(
                name="新购升级与支出流水",
                result=(
                    f"同号同额 {matched}/{len(purchases)} 笔 · 缺少单号 {usable[None]} 笔"
                    if aligned
                    else "流水缺失或截止日不同"
                ),
                gap=None,
            )
        )
    for k in sorted((charges.keys() | counts.keys() | buys.keys()) - linked, key=str):
        day, product, iid, amount = k
        checks.append(
            dict(
                name="订购待核实",
                result=f"{day} · {product} · {iid or '无实例'} · 单笔 {amount:.2f} 元 · 账单 {charges[k]} 行，续订子单 {counts[k]} 笔，新购升级 {buys[k]} 笔",
                gap=None,
            )
        )
    if aligned:
        for ref, amount in parents.items():
            if amount != expenses.get(ref):
                checks.append(
                    dict(
                        name="流水待核实",
                        result=f"主单摘要 {ref[:10]} · 订单 {amount:.2f} 元 · "
                        + ("未找到对应流水" if ref not in expenses else "订单减流水"),
                        gap=amount - expenses[ref] if ref in expenses else None,
                    )
                )
    return checks


def contract_versions(db, config, today):
    from cloudlens.core.framework_contract import SavingsOpportunityScanner
    from cloudlens.core.services.renewal_watch import watch_key

    from cloudlens.core.services.renewal_history import selected

    version = selected(db, watch_key(config))
    versions = [
        (c.get("title") or c.get("contract_no") or "框架合同", c, version == "active" and c.get("status") == "active")
        for c in SavingsOpportunityScanner().store.list_contracts(config.name)
    ]
    for r in db.query(
        "SELECT version_id,filename,terms FROM ecs_watch_versions WHERE scope_id=%s ORDER BY version_id",
        (watch_key(config),),
    ):
        versions.append(
            (
                r["filename"],
                json.loads(r["terms"]) if isinstance(r["terms"], str) else r["terms"],
                version == r["version_id"],
            )
        )
    out = []
    for name, c, active in versions:
        end = str(c.get("effective_to") or "")
        remaining = (date.fromisoformat(end[:10]) - today).days if end else None
        terms = []
        for t in (c.get("rules") or {}).get("price_terms", []):
            if not t.get("code") or t.get("payable") is None:
                continue
            terms.append(
                dict(
                    code=t["code"],
                    target=t.get("target"),
                    duration=t.get("duration"),
                    families=sorted(t.get("families") or []),
                    rate=t["payable"],
                )
            )
        out.append(
            dict(
                name=name,
                active=active,
                start=str(c.get("effective_from") or ""),
                end=end,
                remaining=remaining,
                terms=terms,
            )
        )
    return sorted(out, key=lambda c: (c["active"], c["start"]), reverse=True)


def gaap_lines(lines, bills):
    """Use only unambiguous account-scoped metadata for the same product and instance."""

    fields = ("product_name", "resource_group", "cost_unit")
    metadata = defaultdict(lambda: defaultdict(set))
    for row in bills:
        for field in fields:
            metadata[row["product_code"], row["instance_id"] or ""][field].add(row.get(field))

    def line(r):
        candidate = metadata.get((r["product"], r["instance"] or ""), {})
        values = {k: next(iter(v)) for k, v in candidate.items() if len(v) == 1}
        return dict(product_code=r["product"], instance_id=r["instance"], amount=D(str(r["cost"])), **values)

    return [line(r) for r in lines]


def allocate_gaap(lines, bills, rules):
    from .planning import distribute

    return distribute(gaap_lines(lines, bills), rules)


def reprice(rows, current, proposal):
    """Replay the same usage at both sets of rates; never extrapolate absent prices."""
    from .planning import match_rate

    first = max(proposal.get("effective_from") or "", proposal.get("rules", {}).get("pricing_from") or "")
    end = proposal.get("effective_to") or ""
    if (
        not proposal.get("effective_from")
        or not first
        or not end
        or first > end
        or not proposal["rules"].get("price_terms")
    ):
        raise ValueError("缺少有效报价条款或起止日期")
    first = date.fromisoformat(first).isoformat()
    date.fromisoformat(end)
    values = defaultdict(lambda: dict(gross=D(0), old=D(0), new=D(0), saving=D(0), count=0))
    skipped = 0
    excluded = D(0)
    for row in rows:
        before = match_rate(row, current)[1]
        after = match_rate(dict(row, day=first), [proposal])[1]
        if before is None or after is None:
            skipped += 1
            excluded += row["amount"]
            continue
        line = values[row["product"], row["code"], row["part"], before, after]
        line["count"] += 1
        line["gross"] += row["gross"]
        line["old"] += row["gross"] * before
        line["new"] += row["gross"] * after
        line["saving"] += row["gross"] * (before - after)
    lines = [dict(product=k[0], code=k[1], part=k[2], before=k[3], after=k[4], **v) for k, v in values.items()]
    return dict(
        start=first,
        end=end,
        excluded=excluded,
        skipped=skipped,
        matched=sum(v["count"] for v in lines),
        warnings=proposal.get("warnings", []),
        totals={k: sum(v[k] for v in lines) if lines else None for k in ("old", "new", "saving")},
        rows=sorted(lines, key=lambda r: -abs(r["saving"])),
    )
