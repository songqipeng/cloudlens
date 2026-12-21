"""Reconcile complete Aliyun daily bills with local MySQL."""

import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from cloudlens.core.bill_fetcher import BillFetcher

TZ = ZoneInfo("Asia/Shanghai")


def ensure_log(db):
    db.execute("""CREATE TABLE IF NOT EXISTS bill_sync_days (
        account_id VARCHAR(100) NOT NULL, day DATE NOT NULL,
        verified BOOLEAN NOT NULL, records INT NOT NULL, error VARCHAR(80),
        checked DATETIME NOT NULL, PRIMARY KEY(account_id, day))""")


def sync_day(fetcher, key, day):
    storage = fetcher._storage
    stamp = str(day)
    error = None
    for attempt in range(3):
        try:
            items = fetcher.fetch_instance_bill(stamp[:7], billing_date=stamp, granularity="DAILY", strict=True)
            storage.insert_bill_items(key, stamp[:7], items, verify_day=stamp)
            error = None
            break
        except Exception as exc:
            error = type(exc).__name__
            if attempt < 2:
                time.sleep(2**attempt)
    storage.db.execute(
        """INSERT INTO bill_sync_days VALUES (%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE verified=VALUES(verified), records=VALUES(records),
        error=VALUES(error), checked=VALUES(checked)""",
        (key, stamp, not error, 0 if error else len(items), error, datetime.now(TZ).replace(tzinfo=None)),
    )
    return not error


def client(account):
    if account.provider != "aliyun":
        raise ValueError("Only Aliyun daily bills are supported")
    return BillFetcher(account.access_key_id, account.access_key_secret, use_database=True)


def ensure_schedule(db):
    ensure_log(db)
    from cloudlens.core.billing.finance import ensure
    ensure(db)
    db.execute("""CREATE TABLE IF NOT EXISTS billing_renewal_periods (
        account_id VARCHAR(100) NOT NULL, day DATE NOT NULL, details JSON NOT NULL,
        PRIMARY KEY(account_id, day))""")
    db.execute("""CREATE TABLE IF NOT EXISTS bill_sync_schedule (
        account_id VARCHAR(100) PRIMARY KEY, enabled BOOLEAN NOT NULL DEFAULT FALSE,
        last_success DATE, lease_until DATETIME, last_error VARCHAR(80))""")
    db.execute("""CREATE TABLE IF NOT EXISTS anomaly_reviews (
        account_id VARCHAR(100) NOT NULL, day DATE NOT NULL, state VARCHAR(20) NOT NULL,
        note VARCHAR(500) NOT NULL, updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        PRIMARY KEY(account_id,day))""")


def pending_days(start, today, verified):
    # Recheck the last three closed days for late charges.
    return [
        today - timedelta(days=i)
        for i in range(1, (today - start).days + 1)
        if i <= 3 or today - timedelta(days=i) not in verified
    ]


def spikes(daily, today):
    for n in range(1, 31):
        day = today - timedelta(days=n)
        costs = [daily.get(day - timedelta(days=i)) for i in range(8)]
        if None in costs:
            continue
        baseline = sum(costs[1:]) / 7
        increase = costs[0] - baseline
        if baseline > 0 and increase >= max(100, baseline * 0.3):
            yield day, costs[0], baseline, increase * 100 / baseline


def detect(db, key, today, config=None):
    from cloudlens.core.billing.renewal_cause import spike_reason
    rows = db.query(
        """SELECT b.billing_date, SUM(b.pretax_amount) amount FROM bill_items b
        JOIN bill_sync_days s ON s.account_id COLLATE utf8mb4_unicode_ci=b.account_id AND s.day=b.billing_date
        WHERE b.account_id=%s AND b.currency='CNY' AND s.verified=1
        AND b.billing_date BETWEEN %s AND %s GROUP BY b.billing_date""",
        (key, str(today - timedelta(days=37)), str(today - timedelta(days=1))),
    )
    daily = {date.fromisoformat(r["billing_date"]): float(r["amount"]) for r in rows}
    for day, cost, baseline, pct in spikes(daily, today):
        reason = spike_reason(db, key, day, config, cost, baseline)
        severity = "critical" if pct >= 100 else "high" if pct >= 50 else "medium"
        db.execute(
            """INSERT INTO cost_anomalies
            (id,account_id,date,current_cost,baseline_cost,deviation_pct,severity,root_cause)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE
            current_cost=VALUES(current_cost), baseline_cost=VALUES(baseline_cost),
            deviation_pct=VALUES(deviation_pct), severity=VALUES(severity),
            root_cause=IF(VALUES(root_cause)='近七日均值对比',root_cause,VALUES(root_cause))""",
            (f"{key}-{day}", key, str(day), cost, baseline, pct, severity, reason),
        )


def run_due():
    from cloudlens.core.database import DatabaseFactory
    from cloudlens.core.config import ConfigManager

    db = DatabaseFactory.create_adapter("mysql")
    ensure_schedule(db)
    now = datetime.now(TZ).replace(tzinfo=None)
    if now.hour < 8:
        return
    today = now.date()
    for a in ConfigManager().list_accounts():
        key = f"{a.access_key_id[:10]}-{a.name}"
        claimed = db.execute(
            """UPDATE bill_sync_schedule SET lease_until=%s
            WHERE account_id=%s AND enabled=1 AND (last_success IS NULL OR last_success<%s)
            AND (lease_until IS NULL OR lease_until<%s)""",
            (now + timedelta(hours=1), key, today, now),
        )
        if not claimed.rowcount:
            continue
        error = None
        try:
            fetcher = client(a)
            fetcher._storage._db = db
            first = db.query_one(
                """SELECT MIN(billing_date) first_day FROM bill_items
                WHERE account_id=%s AND billing_date LIKE '____-__-__'""",
                (key,),
            )["first_day"]
            start = date.fromisoformat(first) if first else today - timedelta(days=37)
            checks = db.query(
                """SELECT s.day,s.checked,s.verified,s.records,b.actual FROM bill_sync_days s
                   LEFT JOIN (SELECT billing_date,COUNT(*) actual FROM bill_items
                     WHERE account_id=%s GROUP BY billing_date) b ON s.day=b.billing_date
                   WHERE s.account_id=%s""",
                (key, key),
            )
            if checks:
                start = min(start, min(row["day"] for row in checks))
            verified = {r["day"] for r in checks if r["verified"] and r["records"] == r["actual"]}
            checked = {r["day"]: r["checked"] for r in checks}
            pending = pending_days(start, today, verified)
            pending[3:] = sorted(pending[3:], key=lambda d: checked.get(d, datetime.min))
            failed = 0
            for day in pending[:60]:
                if not sync_day(fetcher, key, day):
                    failed += 1
                time.sleep(0.3)
            detect(db, key, today, a)
            from cloudlens.core.billing.renewal_cause import evidence
            for day in pending[:3]:
                evidence(db, key, day, a)
            from cloudlens.core.billing.finance import sync, sync_parts, sync_terms
            try:
                sync(db,key,a,today)
                sync_terms(db,key,a,pending[:3])
                sync_parts(db,key,a,today)
                from cloudlens.core.billing.planning import sync_details
                sync_details(db,key,a,[str(day)[:10] for day in pending[:3]] or [str(today-timedelta(days=1))])
            except Exception:
                import logging
                logging.warning("Finance sync unavailable; keeping last complete snapshot")
            try:
                from web.backend.services.operations import prepare_month
                prepare_month(a)
            except Exception as exc:
                import logging
                logging.warning("Month-end draft deferred: %s",type(exc).__name__)
            try:
                from cloudlens.core.billing.expiry import refresh
                refresh(db,key,a)
            except Exception as exc:
                import logging
                logging.warning("Expiry inventory deferred: %s",type(exc).__name__)
            try:
                from web.backend.services.operations import prepare_archives
                prepare_archives(a)
            except Exception as exc:
                import logging
                logging.warning("Quarter and year reports deferred: %s",type(exc).__name__)
            from cloudlens.core.enterprise import daily_governance

            daily_governance(a.name, key, today)
            from cloudlens.core.budget_manager import BudgetStorage

            budgets = BudgetStorage()
            for budget in budgets.list_budgets(key):
                if budget.start_date.date() <= today <= budget.end_date.date():
                    try:
                        budgets.calculate_budget_status(budget, key, fetcher._storage)
                    except Exception:
                        error = "BudgetSnapshotFailed"
            if failed or len(pending) > 60:
                error = "Incomplete"
        except Exception as exc:
            error = type(exc).__name__
        db.execute(
            """UPDATE bill_sync_schedule SET last_success=COALESCE(%s,last_success),
            last_error=%s, lease_until=NULL WHERE account_id=%s""",
            (today if not error else None, error, key),
        )
