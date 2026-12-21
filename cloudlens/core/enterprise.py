"""Tenant-scoped charge normalization, decision support and approval queue."""

import csv
from functools import lru_cache
import io
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from cloudlens.core.database import DatabaseFactory

PERMISSIONS = {
    "viewer": {"read"},
    "analyst": {"read", "import", "submit"},
    "approver": {"read", "approve", "audit"},
    "operator": {"read", "execute"},
    "auditor": {"read", "audit", "events"},
    "owner": {"read", "import", "submit", "approve", "execute", "audit", "events", "manage"},
}

DDL = [
    """CREATE TABLE IF NOT EXISTS ent_probe (
    org CHAR(32),channel VARCHAR(20),request_id CHAR(32),sent BOOLEAN DEFAULT 0,attempts INT DEFAULT 0,
    PRIMARY KEY(org,channel,request_id))""",
    """CREATE TABLE IF NOT EXISTS ent_cursor (
    org CHAR(32),channel VARCHAR(30),last_id BIGINT,PRIMARY KEY(org,channel))""",
    """CREATE TABLE IF NOT EXISTS ent_work (
    org CHAR(32),id CHAR(32),owner VARCHAR(128),due DATE,raised BOOLEAN DEFAULT 0,PRIMARY KEY(org,id),INDEX deadlines(raised,due))""",
    """CREATE TABLE IF NOT EXISTS ent_change (
    org CHAR(32),id CHAR(32),prior DECIMAL(16,2),proposed DECIMAL(16,2),applied BIGINT,
    reverted BOOLEAN DEFAULT 0,PRIMARY KEY(org,id))""",
    """CREATE TABLE IF NOT EXISTS ent_org (
    id CHAR(32) PRIMARY KEY, name VARCHAR(100) UNIQUE NOT NULL, account VARCHAR(100) UNIQUE,
    threshold DECIMAL(16,2) DEFAULT NULL)""",
    """CREATE TABLE IF NOT EXISTS ent_member (
    org CHAR(32), username VARCHAR(128), department VARCHAR(100), role VARCHAR(24),
    PRIMARY KEY(org,username))""",
    """CREATE TABLE IF NOT EXISTS ent_charge (
    org CHAR(32), provider VARCHAR(16), source VARCHAR(128), line_id VARCHAR(200),
    day DATE, product VARCHAR(200), region VARCHAR(128), resource VARCHAR(255),
    amount DECIMAL(30,12), currency CHAR(3), PRIMARY KEY(org,provider,source,line_id),
    INDEX by_day(org,day))""",
    """CREATE TABLE IF NOT EXISTS ent_case (
    id CHAR(32) PRIMARY KEY, org CHAR(32), title VARCHAR(300), origin VARCHAR(100),
    author VARCHAR(128), reviewer VARCHAR(128), state VARCHAR(20), reason VARCHAR(500),
    created TIMESTAMP DEFAULT CURRENT_TIMESTAMP, UNIQUE KEY once_only(org,origin))""",
    """CREATE TABLE IF NOT EXISTS ent_event (
    id BIGINT AUTO_INCREMENT PRIMARY KEY, org CHAR(32), actor VARCHAR(128), action VARCHAR(50),
    detail VARCHAR(600), created TIMESTAMP DEFAULT CURRENT_TIMESTAMP, INDEX stream(org,id))""",
    """CREATE TABLE IF NOT EXISTS ent_read (
    org CHAR(32), username VARCHAR(128), cursor_id BIGINT, PRIMARY KEY(org,username))""",
]


@lru_cache(maxsize=1)
def database():
    db = DatabaseFactory.create_adapter("mysql")
    from cloudlens.core.enterprise_ops import DDL as extensions
    for sql in DDL + extensions:
        db.execute(sql + " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin")
    return db


@contextmanager
def transaction(db):
    db.begin_transaction()
    try:
        yield
        db.commit()
    except Exception:
        db.rollback()
        raise


def event(db, org, actor, action, detail):
    db.execute("INSERT INTO ent_event(org,actor,action,detail) VALUES (%s,%s,%s,%s)", (org, actor, action, detail))


# Native line identifiers prevent repeated imports from double counting.
FIELDS = {
    "aws": (
        "lineItem/UsageAccountId",
        "identity/LineItemId",
        "lineItem/UsageStartDate",
        "lineItem/ProductCode",
        "product/region",
        "lineItem/ResourceId",
        "lineItem/UnblendedCost",
        "lineItem/CurrencyCode",
    ),
    "azure": (
        "SubscriptionId",
        "LineId",
        "Date",
        "MeterCategory",
        "ResourceLocation",
        "ResourceId",
        "CostInBillingCurrency",
        "BillingCurrencyCode",
    ),
    "aliyun": ("OwnerID", "LineId", "BillingDate", "ProductName", "Region", "InstanceID", "PretaxAmount", "Currency"),
}


def normalize(org, provider, text, today):
    fields = FIELDS[provider]
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    if (
        not reader.fieldnames
        or len(set(reader.fieldnames)) != len(reader.fieldnames)
        or not set(fields).issubset(reader.fieldnames)
    ):
        raise ValueError("缺少必需列，请对照模板")
    rows = []
    seen = set()
    for n, row in enumerate(reader, 2):
        values = [(row[k] or "").strip() for k in fields]
        source, line, day, product, region, resource, cost, currency = values
        try:
            stamp = date.fromisoformat(day.split("T")[0])
            amount = Decimal(cost)
            if (
                not amount.is_finite()
                or amount.copy_abs() >= 10**18
                or amount.as_tuple().exponent < -12
                or stamp > today
                or stamp.year < 2000
                or not all([source, line, product])
                or not currency.isascii()
                or not currency.isalpha()
                or len(currency) != 3
                or (source, line) in seen
                or None in row
                or n > 5001
                or any(len(s) > size for s, size in zip(values, [128, 200, 40, 200, 128, 255, 50, 3]))
            ):
                raise ValueError
        except (ValueError, InvalidOperation):
            raise ValueError(f"第 {n} 行格式错误、标识重复或超出 5000 行限制") from None
        seen.add((source, line))
        rows.append((org, provider, source, line, stamp, product, region, resource, amount, currency.upper()))
    if not rows:
        raise ValueError("没有明细")
    return rows


def decision(daily):
    """Fit a local day-of-week and lag based estimator; never transmit billing data."""
    if len(daily) < 29:
        return None
    try:
        from sklearn.ensemble import ExtraTreesRegressor
    except ImportError:
        return None

    days = sorted(daily)
    if (days[-1] - days[0]).days + 1 != len(days):
        return None
    values = [float(daily[d]) for d in days]

    def features(i):
        return [days[i].weekday(), values[i - 1], values[i - 7], sum(values[i - 7 : i]) / 7]

    model = ExtraTreesRegressor(n_estimators=64, random_state=42, min_samples_leaf=2)
    model.fit([features(i) for i in range(7, len(days) - 1)], values[7:-1])
    expected = float(model.predict([features(len(days) - 1)])[0])
    return {
        "day": days[-1],
        "expected": round(expected, 2),
        "actual": round(values[-1], 2),
        "delta": round(values[-1] - expected, 2),
        "samples": len(days) - 8,
    }


def candidates(db, key, today, threshold):
    if threshold is None:
        return []
    return db.query(
        """SELECT a.date,a.current_cost-a.baseline_cost increase_amount
        FROM cost_anomalies a WHERE a.account_id=%s AND a.date BETWEEN %s AND %s
        AND a.current_cost-a.baseline_cost >= %s
        AND NOT EXISTS (SELECT 1 FROM anomaly_reviews r WHERE r.account_id=%s
            AND r.day=a.date AND r.state='resolved')
        AND (SELECT COUNT(*) FROM bill_sync_days s WHERE s.account_id=%s AND s.verified=1
            AND s.day BETWEEN DATE_SUB(a.date,INTERVAL 7 DAY) AND a.date)=8
        ORDER BY a.date DESC""",
        (key, str(today - timedelta(days=30)), str(today - timedelta(days=1)), threshold, key, key),
    )


def automate(db, org, key, today):
    rule = db.query_one("SELECT threshold FROM ent_org WHERE id=%s FOR UPDATE", (org,))
    created = 0
    for row in candidates(db, key, today, rule["threshold"]):
        origin = "spike-" + str(row["date"])
        if db.query_one("SELECT id FROM ent_case WHERE org=%s AND origin=%s", (org, origin)):
            continue
        title = f"{row['date']} 费用高出基线 ¥{row['increase_amount']:,.2f}，请核对订购、用量和续费"
        case = uuid4().hex
        db.execute(
            """INSERT INTO ent_case(id,org,title,origin,author,state)
            VALUES (%s,%s,%s,%s,'system','pending')""",
            (case, org, title, origin),
        )
        if row["increase_amount"]>=10000:
            from cloudlens.core.enterprise_ops import route_case
            route_case(db,org,case,row["increase_amount"],"normal")
        event(db, org, "system", "rule.submit", case + " " + title)
        created += 1
    return created


def daily_governance(account, key, today):
    db = database()
    org = db.query_one("SELECT id FROM ent_org WHERE account=%s AND threshold IS NOT NULL", (account,))
    if org:
        with transaction(db):
            automate(db, org["id"], key, today)
