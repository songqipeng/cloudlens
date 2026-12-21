"""Daily ECS renewal checks for accounts with verified bill synchronization."""

import json
import logging
from datetime import datetime, timedelta
from uuid import uuid4

from cloudlens.core.bill_sync import TZ
from cloudlens.core.enterprise import transaction
from cloudlens.core.services.renewal_history import attach_handling, basis, carry_alerts, ensure_history, last_report, record
from cloudlens.core.services.renewals import report_with_parts
from cloudlens.core.services.utilization import cache_type

logger = logging.getLogger(__name__)


def summarize(rows, now):
    alerts = {}
    gaps = set()
    for row in rows:
        iid, days = row["instance_id"], row["days"]
        def add(kind, items=None):
            alerts[iid, kind] = dict(instance=iid, kind=kind, expires=row.get("expires"),
                                     day=row.get("day"), items=sorted(set(items or [])))
            if kind in ("review", "full_price", "mismatch"):
                alerts[iid, kind]["evidence"] = dict(
                    amount=row.get("amount"), gross=row.get("gross"), parts_total=row.get("parts_total"),
                    parts_gross=row.get("parts_gross"),
                    lines=sorted([p["item"], str(p["gross"]), str(p["amount"]), str(p.get("candidate_rate"))]
                                 for p in row.get("parts", []) if p["item"] in (items or [])),
                )
        if days is None:
            add("unknown_expiry")
        elif days <= 30:
            add("expired" if days < 0 else "today" if days == 0 else
                "one" if days == 1 else "week" if days <= 7 else "month")
        state = row["check"]
        parts = row.get("parts", [])
        if state in ("review", "unavailable", "mismatch", "no_order"):
            add(state, [p["item"] for p in parts if p["check"] == "review"])
        if state in ("partial", "no_terms", "scope", "outside", "unknown", "mixed", "multiple") or any(
            p["check"] not in ("review", "within") for p in parts
        ):
            gaps.add(iid)
        full = [p["item"] for p in parts if p["gross"] > 0 and p["amount"] >= p["gross"]
                and p["check"] not in ("review", "within")]
        if full:
            add("full_price", full)
    return dict(checked=now.isoformat(), total=len(rows), matched=sum(bool(r.get("parts")) for r in rows),
                gaps=len(gaps), alerts=list(alerts.values()))


def watch_key(config):
    from hashlib import sha256
    return sha256(f"{config.name}:{cache_type(config)}".encode()).hexdigest()


def ensure_watch(db):
    ensure_history(db)
    db.execute("""CREATE TABLE IF NOT EXISTS ecs_renewal_watch (
        scope_id VARCHAR(100) PRIMARY KEY, completed DATE, snapshot JSON,
        token CHAR(32), lease_until DATETIME, failure VARCHAR(80))""")


def status(db, config, now=None):
    now = now or datetime.now(TZ)
    key = f"{config.access_key_id[:10]}-{config.name}"
    ensure_watch(db)
    row = db.query_one(
        """SELECT s.enabled, s.last_success, w.snapshot, w.failure, w.lease_until, w.token
           FROM bill_sync_schedule s LEFT JOIN ecs_renewal_watch w ON w.scope_id=%s
           WHERE s.account_id=%s""", (watch_key(config), key))
    if not row or not row["enabled"]:
        return {"state": "disabled"}
    snapshot = row["snapshot"] or {}
    if isinstance(snapshot, str):
        snapshot = json.loads(snapshot)
    state = "pending"
    if row["token"] and row["lease_until"] and row["lease_until"] > now.replace(tzinfo=None):
        state = "running"
    elif row["failure"]:
        state = "failed"
    elif row["last_success"] != now.date():
        state = "waiting"
    elif snapshot.get("checked", "")[:10] == str(now.date()):
        state = "complete"
    attach_handling(db, watch_key(config), snapshot)
    return dict(state=state, **snapshot)


def inspect_account(db, config, now):
    from cloudlens.core.cache import CacheManager
    from cloudlens.core.framework_contract import FrameworkContractStore
    from cloudlens.core.services.analysis_service import AnalysisService

    cache = CacheManager()
    key = cache_type(config)
    fleet = cache.get(key, config.name)
    if (not fleet or datetime.fromisoformat(fleet["checked"]).astimezone(TZ).date() != now.date()
            or fleet.get("skipped") or fleet.get("failed_regions")):
        AnalysisService.analyze_idle_resources(config.name, days=7, force_refresh=True)
        fleet = cache.get(key, config.name)
    if (not fleet or fleet.get("skipped") or fleet.get("failed_regions")
            or datetime.fromisoformat(fleet["checked"]).astimezone(TZ).date() != now.date()):
        raise RuntimeError("Incomplete ECS inventory")
    contracts = [c for c in FrameworkContractStore().list_contracts(config.name) if c["status"] == "active"]
    contracts, meta = basis(db, watch_key(config), contracts)
    rows = report_with_parts(db, config, fleet, contracts, refresh=True)
    return dict(summarize(rows, datetime.now(TZ)), basis=meta)


def run_account(db, config, now):
    scope = watch_key(config)
    key = f"{config.access_key_id[:10]}-{config.name}"
    day = now.date()
    stamp = now.replace(tzinfo=None)
    token = uuid4().hex
    db.execute("""INSERT IGNORE INTO ecs_renewal_watch(scope_id)
        SELECT %s FROM bill_sync_schedule WHERE account_id=%s AND enabled=1""", (scope, key))
    claim = db.execute("""UPDATE ecs_renewal_watch SET token=%s, lease_until=%s
        WHERE scope_id=%s AND (completed IS NULL OR completed<%s)
        AND (lease_until IS NULL OR lease_until<=%s)
        AND EXISTS (SELECT 1 FROM bill_sync_schedule
            WHERE account_id=%s AND enabled=1 AND last_success=%s)""",
        (token, stamp + timedelta(hours=2), scope, day, stamp, key, day))
    if not claim.rowcount:
        return
    try:
        report = inspect_account(db, config, now)
        incomplete = any(a["kind"] == "unavailable" for a in report["alerts"])
        with transaction(db):
            owned = db.query_one("SELECT 1 FROM ecs_renewal_watch WHERE scope_id=%s AND token=%s FOR UPDATE",
                                 (scope, token))
            if not owned:
                return
            if report.get("basis"):
                carry_alerts(report, *last_report(db, scope))
            record(db, scope, "run", report)
            db.execute("""UPDATE ecs_renewal_watch SET snapshot=%s, completed=%s, failure=%s,
                lease_until=%s, token=NULL WHERE scope_id=%s AND token=%s""",
                (json.dumps(report), None if incomplete else day, "Incomplete" if incomplete else None,
                 stamp + timedelta(hours=1) if incomplete else None, scope, token))
    except Exception as exc:
        with transaction(db):
            if db.query_one("SELECT 1 FROM ecs_renewal_watch WHERE scope_id=%s AND token=%s FOR UPDATE",
                            (scope, token)):
                record(db, scope, "failed", {"error": type(exc).__name__})
                db.execute("""UPDATE ecs_renewal_watch SET token=NULL, failure=%s, lease_until=%s
                    WHERE scope_id=%s AND token=%s""", (type(exc).__name__[:80], stamp + timedelta(hours=1), scope, token))
        raise


def run_due():
    from cloudlens.core.config import ConfigManager
    from cloudlens.core.database import DatabaseFactory

    now = datetime.now(TZ)
    if now.hour < 8:
        return
    db = DatabaseFactory.create_adapter("mysql")
    ensure_watch(db)
    for config in ConfigManager().list_accounts():
        if config.provider == "aliyun":
            try:
                run_account(db, config, datetime.now(TZ))
            except Exception as exc:
                logger.warning("Renewal watch failed: %s", type(exc).__name__)
