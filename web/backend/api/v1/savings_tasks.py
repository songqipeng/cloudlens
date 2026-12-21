"""Manual savings follow-up. No cloud provider mutations."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Optional
from hashlib import sha256
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from cloudlens.core.database import DatabaseFactory
from cloudlens.core.bill_sync import ensure_schedule
from web.backend.api.dependencies import get_account
from web.backend.auth_middleware import get_current_username, get_current_user
from web.backend.api.v1.savings_review import Evidence, Action, transition

router = APIRouter(prefix="/api/optimization/tasks")


class Opportunity(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    instance: str = Field(default="", max_length=255)
    annual: float = Field(ge=0, lt=1e14, allow_inf_nan=False)


class Execution(BaseModel):
    executed: date
    note: str = Field(min_length=1, max_length=500)


def today():
    return datetime.now(ZoneInfo("Asia/Shanghai")).date()


def storage(account):
    config = get_account(account)
    scope = f"{config.access_key_id[:10]}-{config.name}"
    db = DatabaseFactory.create_adapter("mysql")
    db.execute("""CREATE TABLE IF NOT EXISTS savings_tasks (
        id CHAR(32) PRIMARY KEY, scope VARCHAR(100) NOT NULL,
        fingerprint CHAR(64) NOT NULL, title VARCHAR(500) NOT NULL,
        instance VARCHAR(255) NOT NULL, annual DECIMAL(16,2) NOT NULL,
        executed DATE, note VARCHAR(500), created TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE KEY opportunity(scope,fingerprint)
    ) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin""")
    db.execute("""CREATE TABLE IF NOT EXISTS savings_flow (
        scope VARCHAR(100) NOT NULL, task_id CHAR(32) NOT NULL, revision INT NOT NULL,
        step VARCHAR(16) NOT NULL, actor VARCHAR(128) NOT NULL, owner VARCHAR(128) NOT NULL,
        note VARCHAR(300) NOT NULL, executed DATE, payload TEXT NOT NULL, recorded TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY(scope,task_id,revision)
    ) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin""")
    return db, scope


@router.post("")
def track(item: Opportunity, account: str = Query(..., min_length=1)):
    db, scope = storage(account)
    title = item.title.strip()
    if not title:
        raise HTTPException(422, "Missing title")
    instance = item.instance.strip()
    key = sha256(f"{instance}\0{title}".encode()).hexdigest()
    db.execute(
        """INSERT INTO savings_tasks(id,scope,fingerprint,title,instance,annual)
        VALUES (%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE id=id""",
        (uuid4().hex, scope, key, title, instance, item.annual),
    )
    return {"success": True}


@router.post("/{task_id}/execute")
def record(task_id: str, action: Execution, account: str = Query(..., min_length=1)):
    if not action.note.strip() or not date(2000, 1, 1) <= action.executed <= today():
        raise HTTPException(422, "Invalid date or note")
    db, scope = storage(account)
    result = db.execute(
        """UPDATE savings_tasks SET executed=%s,note=%s
        WHERE scope=%s AND id=%s AND executed IS NULL AND NOT EXISTS
        (SELECT 1 FROM savings_flow f WHERE f.scope=savings_tasks.scope AND f.task_id=savings_tasks.id)""",
        (action.executed, action.note.strip(), scope, task_id),
    )
    if not result.rowcount:
        raise HTTPException(409, "Task unavailable or already executed")
    return {"success": True}


def compare(task, rows, now):
    day = task["executed"]
    if not day:
        return "planned"
    if not task["instance"]:
        return "manual"
    if day + timedelta(days=7) >= now:
        return "waiting"
    amounts = {str(r["billing_date"]): r["amount"] for r in rows}
    values = [amounts.get(str(day + timedelta(days=i))) for i in range(-7, 8) if i]
    if None in values:
        return "missing"
    before, after = sum(values[:7]), sum(values[7:])
    task.update(before=before, after=after, difference=before - after)
    return "compared"


@router.get("")
def tasks(account: str = Query(..., min_length=1)):
    db, scope = storage(account)
    items = db.query(
        """SELECT id,title,instance,annual,executed,note FROM savings_tasks
        WHERE scope=%s ORDER BY created DESC,id""",
        (scope,),
    )
    now = today()
    daily = {}
    if any(compare(item, [], now) == "missing" for item in items):
        ensure_schedule(db)
        rows = db.query(
            """SELECT t.id,b.billing_date,SUM(b.pretax_amount) AS amount
            FROM savings_tasks t JOIN bill_items b
            ON b.account_id=t.scope AND b.instance_id=t.instance
            WHERE t.scope=%s AND t.instance<>'' AND b.currency='CNY'
            AND (NOT EXISTS (SELECT 1 FROM bill_sync_schedule WHERE account_id=%s AND enabled=1)
                OR EXISTS (SELECT 1 FROM bill_sync_days WHERE account_id=%s AND day=b.billing_date AND verified=1))
            AND b.billing_date BETWEEN DATE_SUB(t.executed,INTERVAL 7 DAY)
            AND DATE_ADD(t.executed,INTERVAL 7 DAY)
            GROUP BY t.id,b.billing_date HAVING COUNT(*)=COUNT(b.pretax_amount)""",
            (scope, scope, scope),
        )
        for row in rows:
            daily.setdefault(row["id"], []).append(row)
    flows = {}
    for event in db.query("SELECT * FROM savings_flow WHERE scope=%s ORDER BY revision", (scope,)):
        flows.setdefault(event["task_id"], []).append(event)
    for item in items:
        item["flow"] = flows.get(item["id"], [])
        item["status"] = compare(item, daily.get(item["id"], []), now)
    return {"success": True, "data": items, "today": now, "monthly": monthly_data(db, scope, now)}


def reporting_months(now):
    months = []
    end = now.replace(day=1)
    for _ in range(6):
        months.append(end.strftime("%Y-%m"))
        end -= timedelta(days=1)
        end = end.replace(day=1)
    return list(reversed(months))


def ensure_ledger(db):
    db.execute("""CREATE TABLE IF NOT EXISTS savings_monthly (
        id BIGINT AUTO_INCREMENT PRIMARY KEY, scope VARCHAR(100) NOT NULL,
        period CHAR(7) NOT NULL, subject CHAR(64) NOT NULL, previous BIGINT NOT NULL,
        task_id CHAR(32), goal DECIMAL(16,2), baseline DECIMAL(16,2), actual DECIMAL(16,2),
        evidence VARCHAR(500) NOT NULL, actor VARCHAR(128) NOT NULL,
        recorded DATETIME NOT NULL, UNIQUE KEY one_revision(scope,period,subject,previous)
    ) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin""")


class MonthlyEntry(BaseModel):
    month: str = Field(pattern=r"^\d{4}-\d{2}$")
    previous: int = Field(default=0, ge=0)
    task_id: Optional[str] = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    goal: Optional[Decimal] = Field(default=None, gt=0, max_digits=16, decimal_places=2)
    baseline: Optional[Decimal] = Field(default=None, ge=0, max_digits=16, decimal_places=2)
    actual: Optional[Decimal] = Field(default=None, ge=0, max_digits=16, decimal_places=2)
    evidence: str = Field(default="", max_length=500)


def entry_subject(entry, task, now):
    if entry.month not in reporting_months(now):
        raise HTTPException(422, "仅支持最近六个月")
    if entry.task_id is None:
        if entry.goal is None or entry.baseline is not None or entry.actual is not None:
            raise HTTPException(422, "请填写有效的月度目标")
        return "goal"
    if not task or not task["executed"] or str(task["executed"])[:7] > entry.month:
        raise HTTPException(422, "所选月份尚未执行该任务")
    if entry.goal is not None or entry.baseline is None or entry.actual is None or not entry.evidence.strip():
        raise HTTPException(422, "请填写基准费用、实际费用和核验依据")
    identity = "instance:" + task["instance"] if task["instance"] else "task:" + entry.task_id
    return sha256(identity.encode()).hexdigest()


@router.post("/monthly")
def save_monthly(entry: MonthlyEntry, account: str = Query(..., min_length=1),
                 actor: str = Depends(get_current_username)):
    db, scope = storage(account)
    ensure_ledger(db)
    task = db.query_one("SELECT executed,instance FROM savings_tasks WHERE scope=%s AND id=%s",
                        (scope, entry.task_id)) if entry.task_id else None
    subject = entry_subject(entry, task, today())
    current = db.query_one("""SELECT id FROM savings_monthly
        WHERE scope=%s AND period=%s AND subject=%s ORDER BY id DESC LIMIT 1""",
        (scope, entry.month, subject))
    if entry.previous != (current["id"] if current else 0):
        raise HTTPException(409, "记录已更新，请刷新后核对")
    try:
        db.execute("""INSERT INTO savings_monthly
            (scope,period,subject,previous,task_id,goal,baseline,actual,evidence,actor,recorded)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (scope, entry.month, subject, entry.previous, entry.task_id, entry.goal, entry.baseline,
             entry.actual, entry.evidence.strip(), actor, datetime.now(ZoneInfo("Asia/Shanghai")).replace(tzinfo=None)))
    except Exception as exc:
        if getattr(exc, "errno", None) == 1062:
            raise HTTPException(409, "记录已更新，请刷新后核对") from exc
        raise
    return {"success": True}


def monthly_summary(rows, now):
    periods = {month: dict(month=month, target=None, target_id=0, net=None, entries=[], history=[])
               for month in reporting_months(now)}
    seen = set()
    for row in sorted(rows, key=lambda r: r["id"], reverse=True):
        key = (row["period"], row["subject"])
        month = periods[row["period"]]
        if key in seen:
            month["history"].append(row)
            continue
        seen.add(key)
        if row["subject"] == "goal":
            month.update(target=row["goal"], target_id=row["id"], target_actor=row["actor"],
                         target_recorded=row["recorded"])
        else:
            month["entries"].append(row)
            month["net"] = (month["net"] or Decimal(0)) + Decimal(str(row["baseline"])) - Decimal(str(row["actual"]))
    return list(periods.values())


def monthly_data(db, scope, now):
    ensure_ledger(db)
    months = reporting_months(now)
    rows = db.query("""SELECT id,period,subject,task_id,goal,baseline,actual,evidence,actor,recorded
        FROM savings_monthly WHERE scope=%s AND period BETWEEN %s AND %s""",
        (scope, months[0], months[-1]))
    return monthly_summary(rows, now)


@router.get("/{task_id}/verification")
def verification(task_id: str, month: str, account: str = Query(..., min_length=1)):
    from cloudlens.core.services.savings_verification import bill_evidence

    now = today()
    if month not in reporting_months(now):
        raise HTTPException(422, "仅支持最近六个月")
    db, scope = storage(account)
    task = db.query_one("SELECT id,executed,instance,title FROM savings_tasks WHERE scope=%s AND id=%s",
                        (scope, task_id))
    if not task:
        raise HTTPException(404, "未找到治理任务")
    ensure_schedule(db)
    if task["instance"].startswith(("rm-","r-","lb-","eip-")):
        from web.backend.services.resource_review import review_evidence
        return {"success":True,"data":review_evidence(get_account(account),task,month)}
    if task.get("title","").startswith("OSS · "):
        return {"success":True,"data":{"reason":"bucket"}}
    return {"success": True, "data": bill_evidence(db, scope, task, month, now)}





@router.post("/{task_id}/normalize")
def normalize(task_id: str, evidence: Evidence, account: str):
    db, scope = storage(account)
    task = db.query_one("SELECT instance FROM savings_tasks WHERE scope=%s AND id=%s", (scope,task_id))
    if not task or not task["instance"]:
        raise HTTPException(422, "需要实例编号")
    return {"instance":task["instance"],"data":evidence.result()}


@router.post("/{task_id}/flow")
def advance(task_id: str, action: Action, account: str, user: dict = Depends(get_current_user)):
    db, scope = storage(account)
    ensure_ledger(db)
    key = (scope,task_id)
    db.begin_transaction()
    try:
        task=db.query_one("SELECT instance,executed FROM savings_tasks WHERE scope=%s AND id=%s FOR UPDATE",key)
        if not task or not task["instance"] or task["executed"]:
            raise HTTPException(409,"需要未入账且有实例的任务")
        history=db.query("SELECT * FROM savings_flow WHERE scope=%s AND task_id=%s ORDER BY revision",key)
        now=today()
        owner=transition(history,action,user,now)
        actor=user["username"]
        if action.step=="assign":
            db.execute("UPDATE savings_tasks SET annual=%s WHERE scope=%s AND id=%s",(action.annual,*key))
        if action.step=="post":
            executed=history[-1]["executed"]
            result=action.evidence.result()
            entry=MonthlyEntry(month=action.month,task_id=task_id,baseline=result["baseline"],actual=result["actual"],evidence=action.note)
            subject=entry_subject(entry,dict(task,executed=executed),now)
            db.execute("""INSERT INTO savings_monthly
                (scope,period,subject,previous,task_id,baseline,actual,evidence,actor,recorded)
                VALUES (%s,%s,%s,0,%s,%s,%s,%s,%s,NOW())""",
                (scope,entry.month,subject,task_id,entry.baseline,entry.actual,"同口径核验 · "+entry.evidence,actor))
            db.execute("UPDATE savings_tasks SET executed=%s,note=%s WHERE scope=%s AND id=%s",
                       (executed,history[-1]["note"],*key))
        db.execute("""INSERT INTO savings_flow(scope,task_id,revision,step,actor,owner,note,executed,payload)
                      VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                   (*key,len(history)+1,action.step,actor,owner,action.note,action.executed,action.model_dump_json()))
        db.commit()
    except Exception as exc:
        db.rollback()
        if getattr(exc,"errno",None)==1062:
            raise HTTPException(409,"同一实例当月已有记录") from exc
        raise
    return {"success":True}
