from datetime import date
from decimal import Decimal
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field
from cloudlens.core.billing import planning
from cloudlens.core.enterprise import transaction
from web.backend.auth_middleware import get_current_username
from web.backend.api.dependencies import get_account
from web.backend.services import operations as ops, business

router = APIRouter(prefix="/api/operations")


class Annual(BaseModel):
    year: int = Field(ge=2000, le=2100)
    resource: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    cash: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    weights: list[int]
    cash_weights: list[int] | None = None
    growth: Decimal = Field(ge=-30, le=30, decimal_places=2)
    rev: int = Field(ge=0)


class Payment(BaseModel):
    product: str = Field(min_length=1, max_length=80)
    instance: str = Field(min_length=1, max_length=180)
    day: date
    amount: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    rev: int = Field(ge=0)
    void: bool = False


class Units(BaseModel):
    label: str = Field(min_length=1, max_length=40)
    volume: Decimal = Field(gt=0, max_digits=22, decimal_places=4)
    rev: int = Field(ge=0)


class Invoice(BaseModel):
    number: str = Field(min_length=1, max_length=100)
    amount: Decimal = Field(max_digits=16, decimal_places=2)
    rev: int = Field(ge=0)
    void: bool = False


def args(account):
    if not account.strip():
        raise HTTPException(422, "请选择账号")
    config = get_account(account)
    return ops.context(config), config


@router.get("")
def overview(account: str, year: int = Query(ge=2000, le=2100)):
    snap, config = args(account)
    return ops.summary(snap, config, year)


@router.get("/balance")
def balance(account: str):
    snap, config = args(account)
    balance = ops.balance(config)
    return dict(**balance, **ops.funding_warning(ops.payment_schedule(*snap[:2]), snap[2], balance["cash"]))


@router.get("/month")
def month(account: str, period: str):
    snap, config = args(account)
    return ops.statement(snap, config, period)


@router.get("/audit")
def audit(account: str, period: str):
    snap, config = args(account)
    rows = ops.contract_audit(snap, config, period)
    start, end = ops.bounds(period)
    snapshots = ops.read(*snap[:2], start, "allparts").get(period, {}).get("rows", {})
    days = [str(d) for d in snap[3] if start <= d <= end]
    return {"rows": rows, "days": len(days), "details": sum(d in snapshots for d in days)}


class DiscountReview(BaseModel):
    subject: str = Field(max_length=80)
    rev: int = Field(ge=0)
    state: Literal["pending", "confirmed", "excluded", "refunded"]
    note: str = Field(min_length=1, max_length=300)


@router.post("/audit/review")
def resolve_discount(account: str, period: str, body: DiscountReview, actor=Depends(get_current_username)):
    snap, config = args(account)
    if not body.note.strip():
        raise HTTPException(422, "请填写复核依据")
    rows = ops.contract_audit(snap, config, period)
    row = next((r for r in rows if r.get("subject") == body.subject), None)
    if not row:
        raise HTTPException(409, "差异记录已变化，请刷新")
    evidence = {k: str(v) for k, v in row.items() if k != "decision"}
    ops.put(
        *snap[:2],
        "discount",
        body.subject,
        body.rev,
        dict(state=body.state, note=body.note.strip(), evidence=evidence),
        actor,
    )
    return {"success": True}


@router.get("/insights")
def insights(account: str, period: str):
    snap, _ = args(account)
    return ops.insights(snap, period)


@router.post("/annual")
def annual(account: str, body: Annual, actor=Depends(get_current_username)):
    snap, _ = args(account)
    cash_weights = body.weights if body.cash_weights is None else body.cash_weights
    for weights in (body.weights, cash_weights):
        if len(weights) != 12 or not all(0 <= v <= 10000 for v in weights) or not sum(weights):
            raise HTTPException(422, "成本和付款均需 12 个有效月度权重")
    payload = dict(
        resource=body.resource,
        cash=body.cash,
        weights=body.weights,
        cash_weights=cash_weights,
        growth=body.growth,
        costs=planning.spread(body.resource, body.weights),
        cashflow=planning.spread(body.cash, cash_weights),
    )
    ops.put(*snap[:2], "annual", str(body.year), body.rev, payload, actor)
    return {"success": True}


@router.post("/payment")
def payment(account: str, body: Payment, actor=Depends(get_current_username)):
    from hashlib import sha256
    from dateutil.relativedelta import relativedelta

    snap, _ = args(account)
    if not body.void and not snap[2] <= body.day <= snap[2] + relativedelta(years=1):
        raise HTTPException(422, "付款日需在未来一年内")
    if not body.product.strip() or not body.instance.strip():
        raise HTTPException(422, "请填写产品和实例")
    subject = sha256(f"{body.product.strip().lower()}|{body.instance.strip()}|{body.day}".encode()).hexdigest()
    prev = ops.records(*snap[:2], "payment").get(subject)
    rev = body.rev
    if not rev and prev and prev["payload"].get("void") and not body.void:
        rev = prev["rev"]
    if body.void and (not prev or prev["payload"].get("void")):
        raise HTTPException(409, "无可取消的付款计划")
    ops.put(
        *snap[:2],
        "payment",
        subject,
        rev,
        dict(
            product=body.product.strip(),
            instance=body.instance.strip(),
            day=body.day,
            amount=body.amount,
            void=body.void,
        ),
        actor,
    )
    return {"success": True}


def lock(db, key, period):
    db.execute(
        """INSERT INTO ops_versions VALUES(%s,'guard',%s,0,'{}','system',NOW())
        ON DUPLICATE KEY UPDATE rev=0""",
        (key, period),
    )
    if db.query_one(
        "SELECT rev FROM ops_versions WHERE scope=%s AND kind='close' AND subject=%s FOR UPDATE", (key, period)
    ):
        raise HTTPException(409, "已锁定账期")


@router.post("/units")
def units(account: str, period: str, body: Units, actor=Depends(get_current_username)):
    snap, _ = args(account)
    ops.bounds(period)
    with transaction(snap[0]):
        lock(*snap[:2], period)
        ops.put(*snap[:2], "units", period, body.rev, dict(label=body.label, volume=body.volume), actor)
    return {"success": True}


@router.post("/invoice")
def invoice(account: str, period: str, body: Invoice, actor=Depends(get_current_username)):
    snap, _ = args(account)
    ops.bounds(period)
    number = body.number.strip()
    if not number:
        raise HTTPException(422, "缺少发票号码")
    with transaction(snap[0]):
        lock(*snap[:2], period)
        existing = ops.records(*snap[:2], "invoice").get(number)
        if existing and existing["payload"]["period"] != period:
            raise HTTPException(409, "该发票已登记至其他账期")
        rev = body.rev
        if not rev and existing and existing["payload"].get("void") and not body.void:
            rev = existing["rev"]
        if body.void and (not existing or existing["payload"].get("void")):
            raise HTTPException(409, "无可作废的发票")
        ops.put(
            *snap[:2],
            "invoice",
            number,
            rev,
            dict(period=period, number=number, amount=body.amount, void=body.void),
            actor,
        )
    return {"success": True}


@router.post("/close")
def close(account: str, period: str, actor=Depends(get_current_username)):
    snap, config = args(account)
    data = business_statement(snap, config, period)
    if (
        data["locked"]
        or not data["complete"]
        or not data["official"]
        or data["cash_through"] != str(ops.bounds(period)[1])
        or data["net"] is None
    ):
        raise HTTPException(409, "仅允许锁定账单、摊销及资金流水完整的已结束月份")
    with transaction(snap[0]):
        lock(*snap[:2], period)
        if business.version(*snap[:2], period)["rev"] != data["business"]["rev"]:
            raise HTTPException(409, "业务归属或经营数据已更新，请刷新")
        if sorted(r["id"] for r in business.ledger(*snap[:2], period)) != data["business"]["ledger_ids"]:
            raise HTTPException(409, "降本台账已更新，请刷新")
        usage = ops.records(*snap[:2], "units").get(period, {}).get("payload", {})
        invoices = [
            dict(**x["payload"], rev=x["rev"])
            for x in ops.records(*snap[:2], "invoice").values()
            if x["payload"]["period"] == period and not x["payload"].get("void")
        ]
        import json

        rules = snap[0].query(
            "SELECT id,field_name,source_value,targets FROM billing_ownership WHERE scope=%s ORDER BY field_name,source_value FOR UPDATE",
            (snap[1],),
        )
        for rule in rules:
            if isinstance(rule["targets"], str):
                rule["targets"] = json.loads(rule["targets"])
        budget = snap[0].query_one(
            "SELECT rev FROM ops_versions WHERE scope=%s AND kind='annual' AND subject=%s ORDER BY rev DESC LIMIT 1 FOR UPDATE",
            (snap[1], period[:4]),
        )
        if (budget or {}).get("rev", 0) != data.get("budget_rev", 0):
            raise HTTPException(409, "年度预算已变化，请刷新")
        if rules != data["rules"]:
            raise HTTPException(409, "分摊规则已更新，请重新确认")
        if usage != data["usage"] or sorted(invoices, key=lambda x: x["number"]) != sorted(
            data["invoices"], key=lambda x: x["number"]
        ):
            raise HTTPException(409, "账期数据已更新，请重新确认")
        ops.put(*snap[:2], "close", period, 0, data, actor)
    return {"success": True}


@router.get("/report")
def report(
    account: str,
    period: str,
    span: Literal["month", "quarter", "year", "draft", "quarterArchive", "yearArchive"],
    fmt: Literal["xlsx", "pdf"],
):
    snap, config = args(account)
    start, _ = ops.bounds(period)
    size = {"yearArchive": 12, "quarterArchive": 3, "draft": 1, "month": 1, "quarter": 3, "year": 12}[span]
    first = (start.month - 1) // size * size + 1
    periods = [f"{start.year}-{i:02d}" for i in range(first, first + size) if date(start.year, i, 1) < snap[2]]
    if not periods:
        raise HTTPException(422, "该期间尚未开始")
    if span.endswith("Archive"):
        archive = ops.records(*snap[:2], "archive").get(ops.archive_id(start, size))
        if not archive:
            raise HTTPException(404, "暂无该周期自动留档")
        data = archive["payload"]["months"]
    else:
        data = [ops.draft(snap, period)] if span == "draft" else [ops.statement(snap, config, m) for m in periods]
    return Response(
        ops.export_statements(data, fmt),
        media_type="application/pdf"
        if fmt == "pdf"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="cloudlens-{period}-{span}.{fmt}"'},
    )


@router.get("/drivers")
def drivers(account: str, day: date):
    snap, _ = args(account)
    return ops.daily_drivers(snap, day)


@router.post("/expiry")
def refresh_expiry(account: str):
    from cloudlens.core.billing.expiry import refresh

    snap, config = args(account)
    failed = refresh(*snap[:2], config)
    return {"failed": failed}


@router.post("/renewal-preview")
def renewal_preview(account: str, period: str, file: UploadFile):
    from cloudlens.core.framework_contract import parse_framework_contract_pdf
    from cloudlens.core.billing.closing import reprice

    snap, config = args(account)
    db, key = snap[:2]
    ops.bounds(period)
    raw = file.file.read(25 * 1024 * 1024 + 1)
    if not raw.startswith(b"%PDF-") or len(raw) > 25 * 1024 * 1024:
        raise HTTPException(422, "请选择 25 MB 以内的 PDF")
    try:
        candidate = parse_framework_contract_pdf(raw)
    except Exception:
        raise HTTPException(422, "合同无法解析，请检查文件和文字层") from None
    owner = db.query_one(
        """SELECT JSON_UNQUOTE(JSON_EXTRACT(raw_data,'$.OwnerID')) owner_id
        FROM bill_items WHERE account_id=%s AND product_code='ecs'
        AND JSON_EXTRACT(raw_data,'$.OwnerID') IS NOT NULL ORDER BY billing_date DESC,id DESC LIMIT 1""",
        (key,),
    )
    if not candidate.get("cloud_uid") or not owner or str(owner["owner_id"]) != str(candidate["cloud_uid"]):
        raise HTTPException(422, "无法确认合同 UID 与当前账号的账单一致")
    lines = ops.pricing_lines(snap, period)
    if not lines:
        raise HTTPException(422, "当期没有可试算的已核对账单")
    try:
        return reprice(lines, ops.rules(db, config), candidate)
    except ValueError:
        raise HTTPException(422, "缺少可识别的报价条款或有效日期") from None


@router.post("/invoices/import")
def import_invoices(
    account: str, period: str, file: UploadFile, confirm: str | None = None, actor=Depends(get_current_username)
):
    return invoice_register(account, period, file, confirm, actor)


def invoice_register(account, period, file, confirm, actor, review_token=None):
    from web.backend.services.invoice_import import compare, parse, LIMIT, workbook

    rows = parse(file.file.read(LIMIT + 1))
    snap, _ = args(account)
    db, key, today, valid, _ = snap
    first, last = ops.bounds(period)
    amounts = [v for day, v in valid.items() if first <= day <= last and day < today]
    if not amounts:
        raise HTTPException(422, "该月没有已核对账单")
    booked = sum(amounts, Decimal(0))
    if confirm is None:
        if db.query_one("SELECT rev FROM ops_versions WHERE scope=%s AND kind='close' AND subject=%s", (key, period)):
            raise HTTPException(409, "已锁定账期")
        plan = compare(rows, account, period, ops.records(db, key, "invoice"), booked)
        if review_token is None:
            return plan
        if plan["token"] != review_token:
            raise HTTPException(409, "文件或账期数据已变化，请重新预览")
        return invoice_excel(workbook(rows, plan), "invoice-review-" + period)
    with transaction(db):
        lock(db, key, period)
        plan = compare(rows, account, period, ops.records(db, key, "invoice"), booked)
        if confirm != plan["token"]:
            raise HTTPException(409, "文件或账期数据已变化，请重新预览")
        if plan["errors"] or not plan["added"]:
            raise HTTPException(422, "有错误或没有新增发票，未导入")
        for line in plan["lines"]:
            if line["action"] == "add":
                ops.put(
                    db,
                    key,
                    "invoice",
                    line["number"],
                    0,
                    dict(period=period, number=line["number"], amount=line["amount"], void=False),
                    actor,
                )
    return {"added": plan["added"], "skipped": plan["skipped"]}


def invoice_excel(content, filename):
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}.xlsx"', "Cache-Control": "no-store"},
    )


@router.get("/invoices/template")
def invoice_template():
    from web.backend.services.invoice_import import workbook

    return invoice_excel(workbook(), "invoice-template")


@router.post("/invoices/review")
def invoice_review(account: str, period: str, file: UploadFile, token: str):
    return invoice_register(account, period, file, None, None, review_token=token)




@router.post("/business")
def save_business(account: str, period: str, body: business.Edit, actor=Depends(get_current_username)):
    snap, config = args(account)
    db, key = snap[:2]
    if ops.bounds(period)[0] >= snap[2]:
        raise HTTPException(422, "请选择已开始的账期")
    snapshot = business_statement(snap, config, period, False)
    if snapshot["locked"]:
        raise HTTPException(409, "已锁定账期")
    report = snapshot["business"]
    allowed = {"bindings": {r["key"] for r in report["assets"]},
               "metrics": {r["name"] for r in report["systems"]},
               "budgets": {r["name"] for r in report["departments"]}}
    if body.key not in allowed[body.kind]:
        raise HTTPException(409, "归属对象已变化，请刷新")
    with transaction(db):
        lock(db, key, period)
        current = business.version(db, key, period)
        if current["rev"] != body.rev:
            raise HTTPException(409, "经营数据已变化，请刷新")
        data = business.update(current["payload"], body)
        ops.put(db, key, "business", period, body.rev, data, actor)
    return {"success": True}


def business_statement(snap, config, period, compare=True):
    from datetime import timedelta
    from web.backend.api.v1.savings_tasks import ensure_ledger

    ensure_ledger(snap[0])
    current = ops.statement(snap, config, period, True)
    if current["locked"] or not compare:
        return current
    data = current["business"]
    data["changes"] = None
    prior = str(ops.bounds(period)[0] - timedelta(days=1))[:7]
    if current["complete"] and prior >= "2000-01":
        try:
            previous = ops.statement(snap, config, prior, True)
        except HTTPException as exc:
            if exc.status_code not in (409, 422):
                raise
            previous = None
        if previous and previous.get("business") and previous["complete"] and previous["official"] == current["official"]:
            data["changes"] = business.compare(data, previous["business"])
    return current


@router.get("/business")
def business_report(account: str, period: str):
    snap, config = args(account)
    report = business_statement(snap, config, period)
    if not report["locked"]:
        from datetime import timedelta

        previous = str(ops.bounds(period)[0] - timedelta(days=1))[:7]
        bindings = business.version(*snap[:2], previous)["payload"].get("bindings", {})
        for asset in report["business"]["assets"]:
            if asset["instance"] and not asset["binding"] and asset["key"] in bindings:
                asset["previous"] = bindings[asset["key"]]
    return {k: report.get(k) for k in ("business", "period", "through", "locked", "complete", "official")}
