"""Enterprise routes. Tenant membership is resolved server-side on every request."""

import csv
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Literal, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from mysql.connector import IntegrityError
from pydantic import BaseModel, Field

from cloudlens.core import ecs_review, enterprise_connectors
from cloudlens.core.auth import get_user_manager
from cloudlens.core.bill_sync import TZ, ensure_schedule
from cloudlens.core.config import ConfigManager
from cloudlens.core.enterprise import (
    FIELDS,
    PERMISSIONS,
    automate,
    candidates,
    database,
    decision,
    event,
    normalize,
    transaction,
)
from cloudlens.core.enterprise_jobs import diagnostics, message_payload, preview_rows, pull, settings, store_rows
from cloudlens.core.enterprise_ops import route_case
from web.backend.auth_middleware import get_current_user, require_admin
from web.backend.services import decision_center, enterprise_sync

router = APIRouter(prefix="/api/enterprise", tags=["enterprise"])


def access(org, user, permission):
    db = database()
    tenant = db.query_one(
        """SELECT o.*,m.role FROM ent_org o LEFT JOIN ent_member m
        ON o.id=m.org AND m.username=%s WHERE o.id=%s""",
        (user["username"], org),
    )
    admin = user.get("role") == "admin"
    if not tenant or (not admin and permission not in PERMISSIONS.get(tenant["role"], set())):
        raise HTTPException(403, "没有该组织的操作权限")
    return db, tenant


def scope(account):
    a = ConfigManager().get_account(account)
    if not a or a.provider != "aliyun":
        raise HTTPException(409, "关联的阿里云账号不可用")
    return f"{a.access_key_id[:10]}-{a.name}"


def clean(value):
    if not value.strip():
        raise HTTPException(422, "请填写有效内容")
    return value.strip()


class Organization(BaseModel):
    name: str = Field(max_length=100)
    account: Optional[str] = None


class Member(BaseModel):
    username: str = Field(max_length=128)
    department: str = Field(max_length=100)
    role: str


class Upload(BaseModel):
    provider: Literal["aws", "azure", "aliyun"]
    csv: str = Field(max_length=3000000)


class Action(BaseModel):
    text: str = Field(max_length=300)


class Application(Action):
    amount: Decimal = Field(default=Decimal(0), ge=0, max_digits=16, decimal_places=2)
    risk: Literal["normal", "high"] = "normal"


class Review(Action):
    state: Literal["approved", "rejected", "done"]


class Rule(BaseModel):
    threshold: Optional[Decimal] = Field(default=None, gt=0, max_digits=16, decimal_places=2)


@router.get("")
def organizations(user=Depends(get_current_user)):
    db = database()
    admin = user["role"] == "admin"
    rows = (
        db.query("SELECT id,name,account,'owner' role FROM ent_org ORDER BY name")
        if admin
        else db.query(
            """SELECT o.id,o.name,o.account,m.role FROM ent_org o JOIN ent_member m ON m.org=o.id
        WHERE m.username=%s ORDER BY o.name""",
            (user["username"],),
        )
    )
    for row in rows:
        row["permissions"] = sorted(PERMISSIONS[row["role"]])
    return {
        "orgs": rows,
        "admin": admin,
        "templates": FIELDS,
        "roles": list(PERMISSIONS),
        "accounts": [a.name for a in ConfigManager().list_accounts() if a.provider == "aliyun"] if admin else [],
    }


@router.post("")
def create(body: Organization, user=Depends(require_admin)):
    db = database()
    name = clean(body.name)
    if body.account:
        scope(body.account)
    org = uuid4().hex
    try:
        with transaction(db):
            db.execute("INSERT INTO ent_org(id,name,account) VALUES (%s,%s,%s)", (org, name, body.account or None))
            event(db, org, user["username"], "org.create", name)
    except IntegrityError:
        raise HTTPException(409, "组织名称或云账号已被绑定")
    return {"id": org}


@router.post("/{org}/members")
def member(org: str, body: Member, user=Depends(get_current_user)):
    db, _ = access(org, user, "manage")
    username = clean(body.username)
    target = get_user_manager().get_user(username)
    if not target or target.get("role") == "admin" or username == user["username"]:
        raise HTTPException(422, "请选择其他已注册的普通用户")
    if body.role not in PERMISSIONS and body.role != "remove":
        raise HTTPException(422, "角色不存在")
    with transaction(db):
        if body.role == "remove":
            db.execute("DELETE FROM ent_member WHERE org=%s AND username=%s", (org, username))
        else:
            db.execute(
                """INSERT INTO ent_member VALUES (%s,%s,%s,%s)
                ON DUPLICATE KEY UPDATE department=VALUES(department),role=VALUES(role)""",
                (org, username, clean(body.department), body.role),
            )
        event(db, org, user["username"], "member." + body.role, username + " · " + body.department)
    return {"success": True}


def upload_rows(org, body, tenant):
    if body.provider == "aliyun" and tenant["account"]:
        raise HTTPException(409, "已接入阿里云自动同步，禁止重复导入")
    try:
        rows = normalize(org, body.provider, body.csv, datetime.now(TZ).date())
    except (ValueError, csv.Error) as exc:
        raise HTTPException(422, str(exc))
    return rows


@router.post("/{org}/charges/preview")
def preview_upload(org: str, body: Upload, user=Depends(get_current_user)):
    db, tenant = access(org, user, "import")
    return preview_rows(db, org, body.provider, upload_rows(org, body, tenant))


@router.get("/{org}/integrations/check")
def check_integrations(org: str, user=Depends(get_current_user)):
    access(org, user, "events")
    row = dict(org=org, id=0, action="case.overdue", detail="示例工单 · 已逾期，请跟进")
    return {
        "checks": diagnostics(settings(org)),
        "examples": {name: message_payload(name, row) for name in ("wecom", "dingtalk", "feishu", "webhook", "email")},
    }


@router.post("/{org}/charges")
def ingest(org: str, body: Upload, user=Depends(get_current_user)):
    db, tenant = access(org, user, "import")
    rows = upload_rows(org, body, tenant)
    store_rows(db, org, user["username"], body.provider, rows)
    return {"rows": len(rows)}


@router.get("/{org}")
def dashboard(org: str, user=Depends(get_current_user)):
    db, t = access(org, user, "read")
    grants = PERMISSIONS["owner" if user["role"] == "admin" else t["role"]]
    today = datetime.now(TZ).date()
    start = today - timedelta(days=30)
    rows = db.query(
        """SELECT provider,currency,product,SUM(amount) amount FROM ent_charge
        WHERE org=%s AND day>=%s AND day<%s GROUP BY provider,currency,product""",
        (org, start, today),
    )
    forecast = None
    matches = []
    sync = None
    if t["account"]:
        key = scope(t["account"])
        ensure_schedule(db)
        sync = db.query_one(
            "SELECT enabled,last_success,last_error FROM bill_sync_schedule WHERE account_id=%s", (key,)
        )
        source = """ FROM bill_items b WHERE b.account_id=%s AND b.billing_date>=%s AND b.billing_date<%s
            AND EXISTS(SELECT 1 FROM bill_sync_days s WHERE s.account_id=%s AND s.day=b.billing_date AND s.verified=1)"""
        rows += list(
            db.query(
                "SELECT 'aliyun' provider,currency,product_name product,SUM(pretax_amount) amount"
                + source
                + " GROUP BY currency,product_name",
                (key, str(start), str(today), key),
            )
        )
        daily = db.query(
            "SELECT billing_date,SUM(pretax_amount) amount" + source + " AND currency='CNY' GROUP BY billing_date",
            (key, str(today - timedelta(days=90)), str(today), key),
        )
        values = {datetime.fromisoformat(r["billing_date"]).date(): r["amount"] for r in daily}
        if today - timedelta(days=1) in values:
            forecast = decision(values)
        matches = candidates(db, key, today, t["threshold"])
    cases = db.query(
        """SELECT c.*,p.levels,p.first_actor,p.amount,p.risk,w.owner,w.due,w.raised,g.prior,g.proposed,g.applied,g.reverted
        FROM ent_case c LEFT JOIN ent_route p USING(org,id) LEFT JOIN ent_work w USING(org,id) LEFT JOIN ent_change g USING(org,id)
        WHERE c.org=%s ORDER BY c.created DESC,c.id DESC""",
        (org,),
    )
    members = (
        db.query("SELECT username,department,role FROM ent_member WHERE org=%s", (org,)) if "manage" in grants else []
    )
    feed = (
        db.query(
            """SELECT id,action,actor,detail,created FROM ent_event WHERE org=%s
        ORDER BY id DESC LIMIT 100""",
            (org,),
        )
        if "audit" in grants
        else []
    )
    delivery = []
    if "events" in grants:
        cfg = settings(org)
        for channel in cfg.get("channels", {}):
            cursor = db.query_one("""SELECT last_id FROM ent_cursor WHERE org=%s AND channel=%s""", (org, channel))
            pending = (
                db.query_one(
                    """SELECT COUNT(*) n FROM ent_event WHERE org=%s AND id>%s
                AND (LEFT(action,5)='case.' OR LEFT(action,7)='notice.' OR action='rule.submit')""",
                    (org, cursor["last_id"]),
                )
                if cursor
                else None
            )
            delivery.append(
                dict(channel=channel, enabled=cfg.get("enabled") is True, pending=pending["n"] if pending else None)
            )
    notices = db.query(
        """SELECT id,action,detail,created FROM ent_event WHERE org=%s
        AND (LEFT(action,7)='notice.' OR action IN ('rule.submit','case.submit','case.first','case.approved','case.rejected','case.done','case.assigned','case.overdue','case.reverted'))
        AND id>COALESCE((SELECT cursor_id FROM ent_read WHERE org=%s AND username=%s),0)
        ORDER BY id LIMIT 50""",
        (org, org, user["username"]),
    )
    return {
        "start": start,
        "end": today - timedelta(days=1),
        "charges": sorted(rows, key=lambda r: (r["currency"], -r["amount"])),
        "decision": forecast,
        "sync": sync,
        "members": members,
        "cases": cases,
        "targets": ecs_review.targets(org, t["account"]) if "manage" in grants else [],
        "exports": list(settings(org).get("exports", {})) if "import" in grants else [],
        "audit": feed,
        "notifications": notices,
        "delivery": delivery,
        "threshold": t["threshold"],
        "matches": matches,
    }


@router.post("/{org}/cases")
def submit(org: str, body: Application, user=Depends(get_current_user)):
    db, _ = access(org, user, "submit")
    uid = uuid4().hex
    title = clean(body.text)
    with transaction(db):
        db.execute(
            "INSERT INTO ent_case(id,org,title,author,state) VALUES (%s,%s,%s,%s,'pending')",
            (uid, org, title, user["username"]),
        )
        route_case(db, org, uid, body.amount, body.risk)
        event(db, org, user["username"], "case.submit", uid + " " + title)
    return {"id": uid}


@router.post("/{org}/cases/{uid}")
def review(org: str, uid: str, body: Review, user=Depends(get_current_user)):
    done = body.state == "done"
    db, tenant = access(org, user, "execute" if done else "approve")
    actor = user["username"]
    reason = clean(body.text)
    with transaction(db):
        case = db.query_one("SELECT * FROM ent_case WHERE org=%s AND id=%s FOR UPDATE", (org, uid))
        if not case or case["state"] != ("approved" if done else "pending"):
            raise HTTPException(409, "工单不存在或状态已变化")
        if actor == (case["reviewer"] if done else case["author"]):
            raise HTTPException(403, "审批人不能是申请人或执行登记人")
        work = db.query_one("SELECT owner FROM ent_work WHERE org=%s AND id=%s", (org, uid))
        if work and ((done and actor != work["owner"]) or (body.state == "approved" and actor == work["owner"])):
            raise HTTPException(403, "负责人需执行，不能审批")
        if done and not work:
            raise HTTPException(409, "请先分派负责人及截止日")
        route = db.query_one("SELECT levels,first_actor FROM ent_route WHERE org=%s AND id=%s FOR UPDATE", (org, uid))
        if route and route["levels"] == 2:
            if route["first_actor"] == actor:
                raise HTTPException(403, "两级审批与执行需不同人员")
            if not done and route["first_actor"]:
                if user.get("role") != "admin" and tenant.get("role") != "owner":
                    raise HTTPException(403, "终审需组织管理员")
            elif not done and body.state == "approved":
                db.execute("UPDATE ent_route SET first_actor=%s WHERE org=%s AND id=%s", (actor, org, uid))
                event(db, org, actor, "case.first", uid + " " + reason)
                return {"success": True, "stage": "final"}
        if done and (case.get("origin") or "").startswith("ecs:"):
            if not work:
                raise HTTPException(409, "请先分派执行人")
            _, action, digest, _ = case["origin"].split(":")
            config = ConfigManager().get_account(tenant["account"])
            if not config or config.provider != "aliyun":
                raise HTTPException(409, "账号不可用")
            allowed = ecs_review.targets(org, tenant["account"])
            target = next((v for v in allowed if ecs_review.binding(config, v, action) == digest), None)
            if not target:
                raise HTTPException(409, "白名单或账号已变更")
            try:
                result = ecs_review.apply(org, config, target, action)
            except Exception:
                raise HTTPException(502, "标签状态无法确认，请核对云端标签后重试") from None
            event(db, org, actor, "ecs." + action, uid + " " + target + " " + result)
        elif done:
            change = db.query_one("SELECT * FROM ent_change WHERE org=%s AND id=%s", (org, uid))
            if change:
                apply_rule(db, org, uid, change, actor, False)
        db.execute(
            "UPDATE ent_case SET state=%s,reviewer=%s,reason=%s WHERE org=%s AND id=%s",
            (body.state, case["reviewer"] if done else actor, reason, org, uid),
        )
        event(db, org, actor, "case." + body.state, uid + " " + reason)
    return {"success": True}


class Assignment(BaseModel):
    owner: str = Field(min_length=1, max_length=128)
    due: date


@router.post("/{org}/assign/{uid}")
def assign(org: str, uid: str, body: Assignment, user=Depends(get_current_user)):
    db, _ = access(org, user, "manage")
    with transaction(db):
        case = db.query_one("SELECT * FROM ent_case WHERE org=%s AND id=%s FOR UPDATE", (org, uid))
        member = db.query_one("SELECT role FROM ent_member WHERE org=%s AND username=%s", (org, body.owner))
        if not case or case["state"] not in ("pending", "approved") or body.due < datetime.now(TZ).date():
            raise HTTPException(409, "工单状态或期限无效")
        route = db.query_one("SELECT first_actor FROM ent_route WHERE org=%s AND id=%s", (org, uid))
        if route and route["first_actor"] == body.owner:
            raise HTTPException(403, "初审人不能执行")
        if not member or "execute" not in PERMISSIONS.get(member["role"], set()) or case["reviewer"] == body.owner:
            raise HTTPException(422, "请选择有执行权限、未审批此单的组织成员")
        db.execute(
            """INSERT INTO ent_work(org,id,owner,due) VALUES(%s,%s,%s,%s)
          ON DUPLICATE KEY UPDATE owner=VALUES(owner),due=VALUES(due),raised=0""",
            (org, uid, body.owner, body.due),
        )
        event(db, org, user["username"], "case.assigned", f"{uid} · {body.owner} · {body.due}")
    return {"success": True}


def apply_rule(db, org, uid, change, actor, reverse):
    current = db.query_one("SELECT threshold FROM ent_org WHERE id=%s FOR UPDATE", (org,))
    old, new = change["prior"], change["proposed"]
    if reverse:
        old, new = new, old
        last = db.query_one("SELECT MAX(id) n FROM ent_event WHERE org=%s AND action='rule.update'", (org,))
        if not change["applied"] or change["reverted"] or last["n"] != change["applied"]:
            raise HTTPException(409, "仅可回滚最后执行的规则")
    if current["threshold"] != old:
        raise HTTPException(409, "规则已变化，请重新申请")
    db.execute("UPDATE ent_org SET threshold=%s WHERE id=%s", (new, org))
    event(db, org, actor, "rule.update", f"{uid} · {old} → {new}")
    if reverse:
        db.execute("UPDATE ent_change SET reverted=1 WHERE org=%s AND id=%s", (org, uid))
        event(db, org, actor, "case.reverted", uid)
    else:
        db.execute("UPDATE ent_change SET applied=LAST_INSERT_ID() WHERE org=%s AND id=%s", (org, uid))


@router.post("/{org}/rollback/{uid}")
def rollback_rule(org: str, uid: str, user=Depends(get_current_user)):
    db, _ = access(org, user, "manage")
    with transaction(db):
        change = db.query_one("SELECT * FROM ent_change WHERE org=%s AND id=%s FOR UPDATE", (org, uid))
        if not change:
            raise HTTPException(404, "无变更")
        apply_rule(db, org, uid, change, user["username"], True)
    return {"success": True}


@router.post("/{org}/rule")
def rule(org: str, body: Rule, user=Depends(get_current_user)):
    db, t = access(org, user, "manage")
    if not t["account"] or t["threshold"] == body.threshold:
        raise HTTPException(409, "需绑定账号且规则有变化")
    uid = uuid4().hex
    title = f"自动提交异常工单阈值（元） {t['threshold'] or '暂停'} → {body.threshold or '暂停'}"
    with transaction(db):
        db.execute(
            "INSERT INTO ent_case(id,org,title,author,state) VALUES(%s,%s,%s,%s,'pending')",
            (uid, org, title, user["username"]),
        )
        db.execute(
            "INSERT INTO ent_change(org,id,prior,proposed) VALUES(%s,%s,%s,%s)",
            (org, uid, t["threshold"], body.threshold),
        )
        route_case(db, org, uid, 0, "high")
        event(db, org, user["username"], "case.submit", uid + " " + title)
    return {"id": uid}


@router.post("/{org}/sync/{provider}")
def sync_export(org: str, provider: Literal["aws", "azure"], user=Depends(get_current_user)):
    db, _ = access(org, user, "import")
    try:
        return {"rows": pull(db, org, provider, user["username"])}
    except Exception:
        raise HTTPException(502, "请核对导出文件地址、有效期和模板格式") from None


@router.post("/{org}/run")
def run(org: str, user=Depends(get_current_user)):
    db, t = access(org, user, "manage")
    if not t["threshold"]:
        raise HTTPException(409, "请先启用规则")
    key = scope(t["account"])
    ensure_schedule(db)
    with transaction(db):
        count = automate(db, org, key, datetime.now(TZ).date())
        event(db, org, user["username"], "rule.run", f"新增 {count} 项")
    return {"created": count}


@router.get("/{org}/events")
def events(org: str, after: int = Query(0, ge=0), user=Depends(get_current_user)):
    db, _ = access(org, user, "events")
    return db.query("SELECT * FROM ent_event WHERE org=%s AND id>%s ORDER BY id LIMIT 100", (org, after))


@router.post("/{org}/read/{cursor}")
def mark(org: str, cursor: int, user=Depends(get_current_user)):
    db, _ = access(org, user, "read")
    db.execute(
        """INSERT INTO ent_read SELECT org,%s,id FROM ent_event WHERE org=%s AND id=%s
        ON DUPLICATE KEY UPDATE cursor_id=GREATEST(cursor_id,VALUES(cursor_id))""",
        (user["username"], org, cursor),
    )
    return {"success": True}


@router.get("/{org}/charges")
def ledger(
    org: str,
    day: date,
    provider: Literal["aws", "azure", "aliyun"],
    offset: int = Query(0, ge=0),
    user=Depends(get_current_user),
):
    """Paginated normalized ledger. No credentials or provider-specific raw payloads."""
    db, t = access(org, user, "events")
    if provider == "aliyun" and t["account"]:
        key = scope(t["account"])
        ensure_schedule(db)
        rows = db.query(
            """SELECT 'aliyun' provider,%s source,CAST(id AS CHAR) line_id,
            billing_date day,product_name product,region,instance_id resource,
            CAST(pretax_amount AS CHAR) amount,currency FROM bill_items
            WHERE account_id=%s AND billing_date=%s
            AND EXISTS(SELECT 1 FROM bill_sync_days WHERE account_id=%s AND day=%s AND verified=1)
            ORDER BY id LIMIT 101 OFFSET %s""",
            (t["account"], key, str(day), key, day, offset),
        )
    else:
        rows = db.query(
            """SELECT provider,source,line_id,day,product,region,resource,
            CAST(amount AS CHAR) amount,currency FROM ent_charge
            WHERE org=%s AND day=%s AND provider=%s ORDER BY source,line_id LIMIT 101 OFFSET %s""",
            (org, day, provider, offset),
        )
    return {"rows": rows[:100], "next_offset": offset + 100 if len(rows) > 100 else None}


@router.get("/{org}/v1/summary")
def compact_summary(org: str, user=Depends(get_current_user)):
    """Compact client view. Keep currencies distinct and exclude billing identifiers."""
    db, tenant = access(org, user, "read")
    today = datetime.now(TZ).date()
    start = today.replace(day=1)
    totals = db.query(
        """SELECT provider,currency,SUM(amount) amount,COUNT(DISTINCT day) days
            FROM ent_charge WHERE org=%s AND day>=%s AND day<%s GROUP BY provider,currency
            ORDER BY provider,currency""",
        (org, start, today),
    )
    if tenant["account"]:
        key = scope(tenant["account"])
        # Bind the scope on both tables: older billing schemas use different account collations.
        ensure_schedule(db)
        totals += db.query(
            """SELECT 'aliyun' provider,b.currency,SUM(b.pretax_amount) amount,COUNT(DISTINCT b.billing_date) days
            FROM bill_items b JOIN bill_sync_days s ON s.account_id=%s AND s.day=b.billing_date
            WHERE b.account_id=%s AND s.verified=1 AND b.billing_date>=%s AND b.billing_date<%s GROUP BY b.currency""",
            (key, key, str(start), str(today)),
        )
    work = db.query_one(
        """SELECT COUNT(*) assigned,COUNT(CASE WHEN due<%s THEN 1 END) overdue
        FROM ent_work JOIN ent_case USING(org,id) WHERE org=%s AND owner=%s AND state IN ('pending','approved')""",
        (today, org, user["username"]),
    )
    return dict(version=1, org=org, start=start, end_exclusive=today, totals=totals, work=work)


class Marker(BaseModel):
    target: str
    action: Literal["add", "remove"]


@router.post("/{org}/marker")
def request_marker(org: str, body: Marker, user=Depends(get_current_user)):
    db, tenant = access(org, user, "manage")
    if body.target not in ecs_review.targets(org, tenant["account"]):
        raise HTTPException(403, "资源不在白名单内")
    config = ConfigManager().get_account(tenant["account"])
    if not config or config.provider != "aliyun":
        raise HTTPException(409, "账号不可用")
    uid = uuid4().hex
    digest = ecs_review.binding(config, body.target, body.action)
    origin = f"ecs:{body.action}:{digest}:{uid[:16]}"
    title = ("添加" if body.action == "add" else "移除") + " ECS 复核标签 · " + tenant["account"] + " · " + body.target
    with transaction(db):
        db.execute(
            "INSERT INTO ent_case(id,org,title,origin,author,state) VALUES(%s,%s,%s,%s,%s,'pending')",
            (uid, org, title, origin, user["username"]),
        )
        route_case(db, org, uid, 0, "high")
        event(db, org, user["username"], "case.submit", uid + " " + title)
    return {"id": uid}


class Probe(BaseModel):
    channel: Literal["wecom", "dingtalk", "feishu"]
    request_id: str = Field(pattern=r"^[a-f0-9]{32}$")


@router.post("/{org}/integrations/test")
def probe(org: str, body: Probe, user=Depends(get_current_user)):
    from cloudlens.core.enterprise_jobs import test_delivery

    db, _ = access(org, user, "manage")
    cfg = settings(org)
    dest = cfg.get("test_channels", {}).get(body.channel)
    if not dest or not cfg.get("enabled") or cfg.get("invalid"):
        raise HTTPException(409, "需要启用独立测试渠道")
    return test_delivery(db, org, user["username"], body.channel, body.request_id, dest)


class Subscription(BaseModel):
    topics: list[str] = Field(max_length=8)
    floor: Decimal = Field(ge=0, max_digits=16, decimal_places=2)


@router.post("/{org}/subscriptions")
def subscribe(org: str, body: Subscription, user=Depends(get_current_user)):
    import json

    from cloudlens.core.enterprise_ops import TOPICS

    db, t = access(org, user, "manage")
    if set(body.topics) - TOPICS.keys() or (body.topics and not t["account"]):
        raise HTTPException(422, "请选择有效主题并绑定已核对的云账号")
    topics = sorted(set(body.topics))
    with transaction(db):
        db.execute(
            """INSERT INTO ent_subscription(org,topics,floor,actor) VALUES(%s,%s,%s,%s)
           ON DUPLICATE KEY UPDATE topics=VALUES(topics),floor=VALUES(floor),actor=VALUES(actor)""",
            (org, json.dumps(topics), body.floor, user["username"]),
        )
        event(db, org, user["username"], "subscription.updated", ",".join(topics))
    return {"success": True}


@router.get("/{org}/subscriptions")
def subscriptions(org: str, user=Depends(get_current_user)):
    from cloudlens.core.enterprise_ops import TOPICS, subscription

    db, _ = access(org, user, "manage")
    return dict(
        **subscription(db, org),
        labels=TOPICS,
        tests=list(settings(org).get("test_channels", {})),
        pending=db.query(
            "SELECT topic,period,detail,due,raised FROM ent_notice WHERE org=%s AND ack IS NULL AND due IS NOT NULL ORDER BY due",
            (org,),
        ),
    )


@router.post("/{org}/ack")
def acknowledge(org: str, topic: str, period: str, user=Depends(get_current_user)):
    db, _ = access(org, user, "manage")
    with transaction(db):
        changed = db.execute(
            "UPDATE ent_notice SET ack=%s WHERE org=%s AND topic=%s AND period=%s AND ack IS NULL AND due IS NOT NULL",
            (user["username"], org, topic, period),
        )
        if not changed.rowcount:
            raise HTTPException(409, "提醒已处理或不存在")
        event(db, org, user["username"], "alert.ack", topic + " " + period)
    return {"success": True}


@router.post("/{org}/reconcile")
def reconcile_external(org: str, body: enterprise_sync.Batch, user=Depends(get_current_user)):
    from web.backend.services import operations as ops

    db, t = access(org, user, "manage")
    start, end = ops.bounds(body.period)
    if start > datetime.now(TZ).date():
        raise HTTPException(422, "账期尚未开始")
    if body.kind == "invoice":
        if not t["account"] or body.provider != "aliyun" or body.currency != "CNY":
            raise HTTPException(422, "发票核对需要绑定阿里云账号和人民币")
        key = scope(t["account"])
        ops.ensure_versions(db)
        saved = ops.records(db, key, "close").get(body.period)
        invoices = (
            saved["payload"]["invoices"]
            if saved
            else [
                r["payload"]
                for r in ops.records(db, key, "invoice").values()
                if r["payload"]["period"] == body.period and not r["payload"].get("void")
            ]
        )
        local = {r["number"]: Decimal(str(r["amount"])) for r in invoices}
    else:
        if body.provider == "aliyun" and t["account"]:
            key = scope(t["account"])
            ensure_schedule(db)
            column = "product_name" if body.kind == "erp" else "instance_id"
            rows = db.query(
                f"""SELECT b.{column} ref_id,SUM(b.pretax_amount) total FROM bill_items b
              JOIN bill_sync_days d ON d.account_id=%s AND d.day=b.billing_date AND d.verified=1
              WHERE b.account_id=%s AND b.currency=%s AND b.billing_date BETWEEN %s AND %s GROUP BY b.{column}""",
                (key, key, body.currency, start, end),
            )
        else:
            column = "product" if body.kind == "erp" else "resource"
            rows = db.query(
                f"""SELECT {column} ref_id,SUM(amount) total FROM ent_charge WHERE org=%s AND provider=%s
              AND currency=%s AND day BETWEEN %s AND %s GROUP BY {column}""",
                (org, body.provider, body.currency, start, end),
            )
        local = {r["ref_id"]: r["total"] if body.kind == "erp" else None for r in rows if r["ref_id"]}
    return enterprise_sync.reconcile(db, org, user["username"], body, local)


@router.get("/{org}/reconcile")
def sync_history(org: str, digest: str | None = None, user=Depends(get_current_user)):
    import json

    db, _ = access(org, user, "events")
    if not digest:
        return db.query(
            "SELECT digest,kind,period,actor,created FROM ent_recon WHERE org=%s ORDER BY created DESC LIMIT 50", (org,)
        )
    r = db.query_one("SELECT report FROM ent_recon WHERE org=%s AND digest=%s", (org, digest))
    if not r:
        raise HTTPException(404, "核对记录不存在")
    return json.loads(r["report"]) if isinstance(r["report"], str) else r["report"]


@router.get("/{org}/metrics")
def prometheus(org: str, user=Depends(get_current_user)):
    from fastapi.responses import PlainTextResponse

    db, _ = access(org, user, "events")
    rows = db.query("SELECT state,COUNT(*) n FROM ent_case WHERE org=%s GROUP BY state", (org,))
    counts = {r["state"]: int(r["n"]) for r in rows}
    lines = ["# TYPE cloudlens_cases gauge"]
    for state in ("pending", "approved", "rejected", "done"):
        lines.append(f'cloudlens_cases{{state="{state}"}} {counts.get(state, 0)}')
    alerts = db.query_one("SELECT COUNT(*) n FROM ent_notice WHERE org=%s AND due IS NOT NULL AND ack IS NULL", (org,))
    lines.extend(["# TYPE cloudlens_unacknowledged gauge", f"cloudlens_unacknowledged {int(alerts['n'])}"])
    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")


@router.post("/{org}/integrations/{name}/check")
def inspect_remote(org: str, name: enterprise_connectors.Name, user=Depends(get_current_user)):
    db, _ = access(org, user, "manage")
    config = settings(org).get("connectors", {}).get(name)
    if not config:
        raise HTTPException(409, "未配置独立只读连接")
    try:
        result = enterprise_connectors.inspect(name, config)
    except Exception:
        event(db, org, user["username"], "connector.failed", name)
        raise HTTPException(502, "外部响应不可用或身份不匹配") from None
    event(db, org, user["username"], "connector.checked", name)
    return result


class MobileQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=300)


class MobileDecision(BaseModel):
    state: Literal["approved", "rejected"]
    text: str = Field(min_length=1, max_length=300)


class MobileResource(BaseModel):
    provider: str
    product: str | None
    resource: str | None
    currency: str
    amount: Decimal


class ResourcePage(BaseModel):
    items: list[MobileResource]
    next_offset: int | None
    day: date


@router.get("/{org}/v1/resources", response_model=ResourcePage)
def app_resources(
    org: str,
    day: date,
    provider: Literal["aliyun", "aws", "azure"],
    offset: int = Query(0, ge=0),
    user=Depends(get_current_user),
):
    db, t = access(org, user, "read")
    if provider == "aliyun" and t["account"]:
        key = scope(t["account"])
        ensure_schedule(db)
        rows = db.query(
            """SELECT 'aliyun' provider,b.product_name product,b.instance_id resource,b.currency,SUM(b.pretax_amount) amount
            FROM bill_items b JOIN bill_sync_days d ON d.account_id=%s AND d.day=b.billing_date
            WHERE b.account_id=%s AND b.billing_date=%s AND d.verified=1
            GROUP BY product_name,instance_id,currency ORDER BY product_name,instance_id,currency LIMIT 101 OFFSET %s""",
            (key, key, day, offset),
        )
    else:
        rows = db.query(
            """SELECT provider,product,resource,currency,SUM(amount) amount FROM ent_charge
            WHERE org=%s AND day=%s AND provider=%s GROUP BY provider,product,resource,currency
            ORDER BY product,resource,currency LIMIT 101 OFFSET %s""",
            (org, day, provider, offset),
        )
    return dict(items=rows[:100], next_offset=offset + 100 if len(rows) > 100 else None, day=day)


@router.get("/{org}/v1/push", responses={200: {"content": {"text/event-stream": {}}}})
def app_push(org: str, after: int = Query(default=0, ge=0), user=Depends(get_current_user)):
    """Bounded SSE batch. Reconnect with after=<last processed event ID>."""
    import json

    from fastapi.responses import Response

    db, _ = access(org, user, "read")
    rows = db.query(
        """SELECT id,action,detail,created FROM ent_event WHERE org=%s AND id>%s
    AND (LEFT(action,7)='notice.' OR LEFT(action,5)='case.' OR action='rule.submit') ORDER BY id LIMIT 50""",
        (org, after),
    )
    body = "retry: 15000\n\n" + "".join(f"id: {r['id']}\ndata: {json.dumps(r, default=str)}\n\n" for r in rows)
    return Response(body, media_type="text/event-stream", headers={"Cache-Control": "no-store"})


@router.get("/{org}/v1/approvals")
def app_queue(org: str, user=Depends(get_current_user)):
    db, _ = access(org, user, "approve")
    return db.query(
        """SELECT c.id,c.title,c.author,c.created,w.owner,w.due,p.amount,p.risk,p.levels,p.first_actor
    FROM ent_case c LEFT JOIN ent_work w USING(org,id) LEFT JOIN ent_route p USING(org,id)
    WHERE c.org=%s AND c.state='pending' ORDER BY c.created,c.id""",
        (org,),
    )


@router.post("/{org}/v1/approvals/{uid}")
def app_review(org: str, uid: str, body: MobileDecision, user=Depends(get_current_user)):
    return review(org, uid, Review(**body.model_dump()), user)


@router.post("/{org}/v1/ask")
def app_ask(org: str, body: MobileQuestion, user=Depends(get_current_user)):
    """Local evidence only. Never pass organization data to a global chatbot."""
    access(org, user, "read")
    q = clean(body.question).lower()
    if any(k in q for k in ("异常", "预测", "偏差", "anomaly", "forecast")):
        view = dashboard(org, user)
        model = view["decision"]
        return dict(
            answer="已核对的昨日费用与本地模型预测对比" if model else "连续核对数据不足或模型不可用",
            evidence=model,
            source="decision",
            through=view["end"],
        )
    if any(k in q for k in ("费用", "成本", "工单", "逾期", "cost", "ticket")):
        data = compact_summary(org, user)
        tickets = any(k in q for k in ("工单", "逾期", "ticket"))
        return dict(
            answer=f"分派给我的工单 {data['work']['assigned']} 条，逾期 {data['work']['overdue']} 条"
            if tickets
            else "；".join(f"{r['provider']} {r['amount']} {r['currency']}" for r in data["totals"]) or "本月暂无账单",
            evidence=data["work"] if tickets else data["totals"],
            source="summary",
            through=data["end_exclusive"] - timedelta(days=1),
        )
    raise HTTPException(422, "支持本月费用、工单与昨日异常预测")




@router.post("/{org}/decisions")
def decisions(org: str, body: decision_center.Question, user=Depends(get_current_user)):
    _, tenant = access(org, user, "read")
    if not tenant["account"]:
        raise HTTPException(409, "需要绑定阿里云账单账号")
    cfg = ConfigManager().get_account(tenant["account"])
    if not cfg or cfg.provider != "aliyun" or cfg.name != tenant["account"]:
        raise HTTPException(409, "组织绑定账号不可用")
    privileged = user.get("role") == "admin" or "audit" in PERMISSIONS.get(tenant["role"], set())
    return decision_center.answer(decision_center.ops.context(cfg), cfg, body, privileged)
