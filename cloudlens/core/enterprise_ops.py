"""Organization subscriptions and observable, idempotent delivery."""

import json
from datetime import timedelta
from decimal import Decimal as D

from cloudlens.core.enterprise import event, transaction

TOPICS = {
    "daily": "日成本",
    "weekly": "周降本",
    "monthly": "月经营",
    "anomaly": "费用异常",
    "contract": "合同到期",
    "renewal": "资源续订",
    "balance": "余额不足",
    "budget": "预算超支",
}
DDL = [
    """CREATE TABLE IF NOT EXISTS ent_recon(org CHAR(32),digest CHAR(64),kind VARCHAR(12),period CHAR(7),actor VARCHAR(128),report JSON,
created TIMESTAMP DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(org,digest))""",
    """CREATE TABLE IF NOT EXISTS ent_route(org CHAR(32),id CHAR(32),amount DECIMAL(16,2),risk VARCHAR(12),levels INT,
first_actor VARCHAR(128),PRIMARY KEY(org,id))""",
    """CREATE TABLE IF NOT EXISTS ent_subscription(org CHAR(32) PRIMARY KEY, topics JSON, floor DECIMAL(16,2),actor VARCHAR(128))""",
    """CREATE TABLE IF NOT EXISTS ent_notice(org CHAR(32),topic VARCHAR(24),period VARCHAR(100),detail VARCHAR(600),due DATETIME,raised BOOLEAN DEFAULT 0,ack VARCHAR(128),PRIMARY KEY(org,topic,period))""",
]


def subscription(db, org):
    row = db.query_one("SELECT topics,floor FROM ent_subscription WHERE org=%s", (org,))
    if not row:
        return dict(topics=[], floor=0)
    if isinstance(row["topics"], str):
        row["topics"] = json.loads(row["topics"])
    return row


def publish(db, org, topic, period, text, now):
    due = None if topic in ("daily", "weekly", "monthly") else now + timedelta(hours=24)
    with transaction(db):
        result = db.execute(
            "INSERT IGNORE INTO ent_notice(org,topic,period,detail,due) VALUES(%s,%s,%s,%s,%s)",
            (org, topic, period, text[:600], due),
        )
        if result.rowcount:
            event(db, org, "scheduler", "notice." + topic, text[:600])


def escalate_notices(db, now):
    for r in db.query(
        "SELECT org,topic,period,detail FROM ent_notice WHERE due<=%s AND ack IS NULL AND raised=0", (now,)
    ):
        with transaction(db):
            changed = db.execute(
                "UPDATE ent_notice SET raised=1 WHERE org=%s AND topic=%s AND period=%s AND ack IS NULL AND raised=0",
                (r["org"], r["topic"], r["period"]),
            )
            if changed.rowcount:
                event(db, r["org"], "scheduler", "notice.overdue", "请组织管理员跟进 · " + r["detail"][:550])


def report_items(snap, config, topics, floor):
    from cloudlens.core.enterprise import candidates
    from web.backend.api.v1.savings_tasks import ensure_ledger
    from web.backend.services import operations as ops

    db, key, today, valid, _ = snap
    yesterday = today - timedelta(days=1)
    month = str(yesterday)[:7]
    last = str(today.replace(day=1) - timedelta(days=1))[:7]
    if "daily" in topics and yesterday in valid:
        yield "daily", str(yesterday), f"{yesterday} 已核对账单税前金额 ¥{valid[yesterday]:.2f}（入账日）"
    if "weekly" in topics:
        ensure_ledger(db)
        end = today - timedelta(days=today.weekday())
        start = end - timedelta(days=7)
        rows = db.query(
            """SELECT m.baseline,m.actual FROM savings_monthly m WHERE m.scope=%s AND m.task_id IS NOT NULL
        AND m.recorded>=%s AND m.recorded<%s AND NOT EXISTS(SELECT 1 FROM savings_monthly n
        WHERE n.scope=m.scope AND n.period=m.period AND n.subject=m.subject AND n.id>m.id AND n.recorded<%s)""",
            (key, start, end, end),
        )
        amount = sum((r["baseline"] - r["actual"] for r in rows), D(0))
        yield (
            "weekly",
            str(start),
            f"{start} 至 {end - timedelta(days=1)} 核验登记 {len(rows)} 条 · "
            + (f"净收益 ¥{amount:.2f}（含修订）" if rows else "无已核验记录"),
        )
    if "monthly" in topics:
        report = ops.statement(snap, config, last, True)
        if report["complete"]:
            systems = (report.get("business") or {}).get("systems", [])
            yield (
                "monthly",
                last,
                f"{last} 经营月报 · 服务期成本 ¥{D(str(report['cost'])):.2f} · "
                + ("官方摊销" if report["official"] else "估算")
                + f" · 已归属系统 {len(systems)} 个 · 资金净额 {report['net'] if report['net'] is not None else '待核对'}",
            )
    if "budget" in topics:
        report = ops.statement(snap, config, month)
        limit = report.get("resource_limit")
        if limit and D(str(report["cost"])) > D(str(limit)):
            yield "budget", month, f"{month} 资源成本 ¥{D(str(report['cost'])):.2f} 超过预算 ¥{limit}"
    if "anomaly" in topics:
        for line in candidates(db, key, today, D("0.01")):
            yield "anomaly", str(line["date"]), f"{line['date']} 异常增量 ¥{line['increase_amount']:.2f}"
    if topics.intersection({"contract", "renewal"}):
        summary = ops.summary(snap, config, today.year)
        for topic, field, attr in (("contract", "contracts", "end"), ("renewal", "expiry", "day")):
            if topic not in topics:
                continue
            dates = sorted(
                str(r[attr])
                for r in summary[field]
                if r.get(attr) and str(today) <= str(r[attr]) <= str(today + timedelta(days=30))
            )
            if dates:
                yield topic, dates[0], f"{TOPICS[topic]} · 30 天内 {len(dates)} 项，最近 {dates[0]}"
    if "balance" in topics:
        amount = ops.balance(config)["cash"]
        if amount < floor:
            yield "balance", str(today), f"现金余额 ¥{amount:.2f} 低于阈值 ¥{floor}"


def run_subscriptions(db, org, account, now):
    from cloudlens.core.config import ConfigManager
    from web.backend.services import operations as ops

    sub = subscription(db, org)
    if not account or not sub["topics"]:
        return
    cfg = ConfigManager().get_account(account)
    snap = ops.context(cfg)
    for topic in sub["topics"]:
        try:
            for item in report_items(snap, cfg, {topic}, sub["floor"]):
                publish(db, org, *item, now)
        except Exception:
            import logging

            logging.warning("Enterprise report unavailable: %s", topic)


def route_case(db, org, uid, amount, risk):
    levels = 2 if risk == "high" or amount >= 10000 else 1
    db.execute(
        "INSERT INTO ent_route(org,id,amount,risk,levels) VALUES(%s,%s,%s,%s,%s)", (org, uid, amount, risk, levels)
    )
    return levels
