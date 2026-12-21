"""Monthly business attribution on top of the service-period ledger."""

import json
from collections import defaultdict
from decimal import Decimal as D
from decimal import localcontext
from hashlib import sha256
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field


class Binding(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    system: str = Field(min_length=1, max_length=100)
    org: str = Field(min_length=1, max_length=200)
    owner: str = Field(min_length=1, max_length=100)
    env: Literal["生产", "测试", "开发", "其他"]


class Metrics(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    api: int | None = Field(default=None, ge=0, lt=10**15)
    orders: int | None = Field(default=None, ge=0, lt=10**15)
    users: int | None = Field(default=None, ge=0, lt=10**15)
    gb: D | None = Field(default=None, ge=0, max_digits=20, decimal_places=6)
    customers: int | None = Field(default=None, ge=0, lt=10**15)
    output: D | None = Field(default=None, ge=0, max_digits=16, decimal_places=2)
    source: str = Field(min_length=1, max_length=200)


class Edit(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    rev: int = Field(ge=0)
    key: str = Field(min_length=1, max_length=255)
    kind: Literal["bindings", "metrics", "budgets"]
    binding: Binding | None = None
    metrics: Metrics | None = None
    budget: D | None = Field(default=None, gt=0, max_digits=16, decimal_places=2)
    remove: bool = False


def update(previous, edit):
    data = {**previous}
    bucket = data[edit.kind] = dict(data.get(edit.kind, {}))
    if edit.remove:
        bucket.pop(edit.key, None)
    elif edit.kind == "metrics" and edit.metrics:
        bucket[edit.key] = edit.metrics.model_dump(mode="json")
    elif edit.kind == "budgets" and edit.budget:
        bucket[edit.key] = str(edit.budget)
    elif edit.kind == "bindings" and edit.binding:
        b = edit.binding
        parts = [part.strip() for part in b.org.split("/")]
        if not all(parts):
            raise HTTPException(422, "组织路径不能有空层级")
        bucket[edit.key] = {**b.model_dump(), "org": "/".join(parts)}
    else:
        raise HTTPException(422, "缺少对应数据")
    return data


def identity(product, instance, department, project):
    return sha256(json.dumps([product, instance, department, project], ensure_ascii=False).encode()).hexdigest()


def version(db, scope, period):
    row = db.query_one(
        """SELECT payload,rev,actor,recorded FROM ops_versions
        WHERE scope=%s AND kind='business' AND subject=%s ORDER BY rev DESC LIMIT 1""",
        (scope, period),
    )
    if not row:
        return dict(rev=0, payload={})
    if isinstance(row["payload"], str):
        row["payload"] = json.loads(row["payload"])
    return row


def lines(official, rows, valid, start, end, prior):
    from datetime import date

    from cloudlens.core.billing.analysis import analyze
    from cloudlens.core.billing.closing import gaap_lines

    if official:
        return gaap_lines(official["rows"], [r for r in rows if date.fromisoformat(r["billing_date"]) in valid])
    fields = ("product_code", "instance_id", "resource_group", "cost_unit", "product_name")
    grouped = analyze(
        ({**r, "business_key": tuple(r.get(k) for k in fields)} for r in rows), valid, start, end, "business_key", prior
    )
    return [
        {**dict(zip(fields, r["name"])), "amount": r["accrued"]}
        for r in grouped["rows"]
        if r["accrued"] or r["charged"]
    ]


def allocate(source, rules, bindings, expected):
    with localcontext() as ctx:
        ctx.prec = 64
        return _allocate(source, rules, bindings, expected)


def _allocate(source, rules, bindings, expected):
    from cloudlens.core.billing.ownership import weights

    matchers = {(r["field_name"], r["source_value"]): r["targets"] for r in rules}
    assets = {}
    before = D(0)
    for line in source:
        product, instance = line.get("product_code") or "", line.get("instance_id") or ""
        before += line["amount"]
        departments = weights(line, "department", matchers)
        projects = weights(line, "project", matchers)
        if sum(ratio for _, ratio in departments) != 1 or any(ratio < 0 for _, ratio in departments):
            raise HTTPException(409, "公共分摊权重异常")
        for (department, ratio), (project, _) in zip(departments, projects, strict=True):
            key = identity(product, instance, department, project)
            asset = assets.setdefault(
                key,
                dict(
                    key=key,
                    product=product,
                    instance=instance,
                    department=department,
                    project=project,
                    binding=bindings.get(key),
                    cost=D(0),
                ),
            )
            asset["cost"] += line["amount"] * ratio
    after = sum((r["cost"] for r in assets.values()), D(0))
    # Grouping repeating service-day fractions changes only the last decimal places.
    if abs(before - after) > D("1e-12") or abs(before - expected) > D("1e-12"):
        raise HTTPException(409, "业务分摊与服务期成本不一致")
    residual = expected - after
    if residual and not assets:
        raise HTTPException(409, "找不到成本对应的资源")
    if residual:
        largest = max(assets.values(), key=lambda r: abs(r["cost"]))
        largest["cost"] += residual
    after = sum((r["cost"] for r in assets.values()), D(0))
    if after != expected:
        raise HTTPException(409, "分摊尾差校正失败")
    return dict(
        before=expected,
        after=after,
        residual=residual,
        assets=sorted(assets.values(), key=lambda a: -abs(a["cost"])),
        unassigned=sum((a["cost"] for a in assets.values() if not a["binding"]), D(0)),
    )


UNITS = {"api": 10000, "orders": 1000, "users": 1, "gb": 1, "customers": 1}


def units(cost, metrics):
    result = {}
    for field, multiple in UNITS.items():
        value = metrics.get(field)
        volume = D(str(value)) if value is not None else None
        result[field] = cost * multiple / volume if volume else None
    return result


def ledger(db, scope, period):
    rows = db.query(
        """SELECT m.id,m.subject,m.baseline,m.actual,t.instance
        FROM savings_monthly m JOIN savings_tasks t ON t.scope=m.scope AND t.id=m.task_id
        WHERE m.scope=%s AND m.period=%s ORDER BY m.id""",
        (scope, period),
    )
    return list({r["subject"]: r for r in rows}.values())


def totals(allocation, config, savings):
    systems = {}
    orgs = {}
    lookup = defaultdict(list)
    unknown = D(0)
    for row in allocation["assets"]:
        if row["instance"]:
            lookup[row["instance"]].append(row)
        b = row.get("binding")
        if not b:
            continue
        s = systems.setdefault(b["system"], dict(name=b["system"], cost=D(0), resources=set()))
        s["cost"] += row["cost"]
        s["resources"].add((row["product"], row["instance"]))
        path = b["org"].split("/")
        for level in range(1, len(path) + 1):
            org = "/".join(path[:level])
            o = orgs.setdefault(org, dict(name=org, cost=D(0), saving=None))
            o["cost"] += row["cost"]
    for entry in savings:
        group = lookup.get(entry["instance"], [])
        net = D(str(entry["baseline"])) - D(str(entry["actual"]))
        total = sum(r["cost"] for r in group)
        if total <= 0 or len({r["product"] for r in group}) != 1 or any(r["cost"] < 0 for r in group):
            unknown += net
            continue
        remaining = net
        for i, r in enumerate(group):
            share = remaining if i == len(group) - 1 else net * r["cost"] / total
            remaining -= share
            if not r.get("binding"):
                unknown += share
                continue
            path = r["binding"]["org"].split("/")
            for level in range(1, len(path) + 1):
                o = orgs["/".join(path[:level])]
                o["saving"] = (o["saving"] or D(0)) + share
    for org in orgs.values():
        budget = config.get("budgets", {}).get(org["name"])
        org["budget"] = budget
        org["execution"] = org["cost"] * 100 / D(budget) if budget else None
    for s in systems.values():
        metrics = config.get("metrics", {}).get(s["name"], {})
        s["resources"] = sorted(s["resources"])
        s["count"] = len(s["resources"])
        s["metrics"] = metrics
        s["units"] = units(s["cost"], metrics)
        s["multiple"] = (
            D(str(metrics["output"])) / s["cost"] if metrics.get("output") is not None and s["cost"] > 0 else None
        )
    return dict(
        systems=sorted(systems.values(), key=lambda s: -s["cost"]),
        departments=sorted(orgs.values(), key=lambda o: o["name"]),
        unknown_saving=unknown,
    )


def report(db, key, period, record, source, rules, cost):
    config = record["payload"]
    allocation = allocate(source, rules, config.get("bindings", {}), cost)
    savings = ledger(db, key, period)
    return dict(
        **allocation,
        **totals(allocation, config, savings),
        rev=record["rev"],
        actor=record.get("actor"),
        ledger_ids=sorted(r["id"] for r in savings),
    )


def compare(current, previous):
    def growth(old, new):
        if old is None or new is None or D(str(old)) <= 0:
            return None
        return (D(str(new)) / D(str(old)) - 1) * 100

    prior = {s["name"]: s for s in previous["systems"]}
    changes = []
    for row in current["systems"]:
        old = prior.pop(row["name"], None)
        if not old:
            changes.append(dict(name=row["name"], status="新增归属", added=row["count"], removed=0))
            continue
        left, right = [set(map(tuple, r["resources"])) for r in (old, row)]
        volumes = {k: growth(old["metrics"].get(k), row["metrics"].get(k)) for k in UNITS}
        change = growth(old["cost"], row["cost"])
        delta = D(str(row["cost"])) - D(str(old["cost"]))
        slower = [k for k, v in volumes.items() if change is not None and v is not None and change - v >= 10]
        status = (
            "成本增长偏快"
            if change is not None and change >= 20 and slower
            else (
                "成本变化待核查"
                if change is not None and abs(change) >= 20
                else "常规波动"
                if change is not None
                else "缺少正基准"
            )
        )
        changes.append(
            dict(
                name=row["name"],
                status=status,
                delta=delta,
                growth=change,
                volumes=volumes,
                added=len(right - left),
                removed=len(left - right),
            )
        )
    for row in prior.values():
        changes.append(dict(name=row["name"], status="本月无归属", added=0, removed=row["count"]))
    return changes
