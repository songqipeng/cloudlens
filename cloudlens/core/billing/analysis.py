"""CNY pretax spend on closed, reconciled billing days."""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from dateutil.relativedelta import relativedelta

from .ownership import weights

DAY = timedelta(days=1)
ZERO = Decimal(0)

DIMENSIONS = (
    "product_name",
    "region",
    "instance_id",
    "subscription_type",
    "resource_group",
    "cost_unit",
    "tag",
    "day",
    "week",
    "month",
    "quarter",
    "year",
    "project",
    "department",
)


def service_days(start, period, unit):
    try:
        count = int(period)
    except (ValueError, TypeError):
        return None
    scale = {
        "年": "years",
        "year": "years",
        "月": "months",
        "month": "months",
        "天": "days",
        "日": "days",
        "day": "days",
        "周": "weeks",
        "week": "weeks",
    }.get(str(unit).strip().lower().rstrip("s"))
    if not scale or not 0 < count <= 3660:
        return None
    try:
        days = (start + relativedelta(**{scale: count}) - start).days
    except (OverflowError, ValueError):
        return None
    return days if 0 < days <= 3660 else None


def allocation(amount, billed, duration, start, end, settled=None):
    """Difference of cumulative accruals conserves the original amount."""

    def through(boundary):
        if settled and boundary >= settled:
            return amount
        n = min(duration, max(0, (boundary - billed).days))
        return amount if n == duration else amount * n / duration

    return through(end + DAY) - through(start)


def bucket(dimension, stamp):
    if dimension == "day":
        return stamp.isoformat()
    if dimension == "week":
        return stamp.strftime("%G-W%V")
    if dimension == "month":
        return stamp.strftime("%Y-%m")
    if dimension == "quarter":
        return f"{stamp.year}-Q{(stamp.month - 1) // 3 + 1}"
    return str(stamp.year)


def reconcile(db, key, today):
    # Count all currencies for reconciliation. Only CNY contributes to CNY totals.
    rows = db.query(
        """SELECT billing_date stamp,COUNT(*) n,
        SUM(IF(currency='CNY',pretax_amount,0)) amount,
        SUM(currency='CNY') cny, COUNT(pretax_amount) priced
        FROM bill_items WHERE account_id=%s AND billing_date<%s GROUP BY billing_date""",
        (key, str(today)),
    )
    log = db.query(
        """SELECT day,records,verified,checked FROM bill_sync_days
        WHERE account_id=%s AND day<%s""",
        (key, today),
    )
    actual = {r["stamp"]: r for r in rows}
    valid = {}
    mismatches = []
    for r in log:
        entry = actual.get(str(r["day"]))
        if r["verified"] and entry and entry["cny"] and entry["n"] == entry["priced"] == r["records"]:
            valid[r["day"]] = entry["amount"]
        else:
            mismatches.append(r["day"])
    return valid, {
        "checked": max((r["checked"] for r in log), default=None),
        "latest": max(valid, default=None),
        "first": min(valid, default=None),
        "verified": len(valid),
        "mismatches": sorted(mismatches),
    }


def total(valid, start, end):
    if start > end:
        return None
    days = (end - start).days + 1
    amounts = [valid.get(start + i * DAY) for i in range(days)]
    return None if None in amounts else sum(amounts, ZERO)


def comparison(valid, today):
    start = today.replace(day=1)
    end = today - DAY
    current = total(valid, start, end)
    previous = start - relativedelta(months=1)
    annual = start - relativedelta(years=1)
    n = (today - start).days

    def base(first):
        # Do not compare unequal numbers of closed days.
        return (
            total(valid, first, first + (n - 1) * DAY) if first + n * DAY <= first + relativedelta(months=1) else None
        )

    last = base(previous)

    def pct(value):
        return round(float((current / value - 1) * 100), 2) if current is not None and value and value > 0 else None

    return {
        "current_month": current,
        "last_month": last,
        "mom": pct(last),
        "yoy": pct(base(annual)),
        "current_cycle": str(start)[:7],
        "last_cycle": str(previous)[:7],
        "current_days": n,
        "comparable_days": n,
        "source": "verified",
        "through": str(end),
        "yesterday": valid.get(end),
        "forecast": current * (start + relativedelta(months=1) - start).days / n if current is not None and n else None,
    }


def analyze(rows, valid, start, end, dimension, prior, search="", rules=()):
    matchers = {(r["field_name"], r["source_value"]): r["targets"] for r in rules}
    temporal = dimension in ("day", "week", "month", "quarter", "year")
    span = (end - start).days + 1
    prior_end = prior + (span - 1) * DAY
    groups = defaultdict(lambda: [ZERO, ZERO, ZERO, ZERO])
    unallocated = 0
    source = {"gross": ZERO, "discount": ZERO, "original": ZERO, "paid": ZERO}
    lines = 0
    carried = ZERO
    savings = ZERO
    estimated = confirmed = 0
    query = search.strip().casefold()
    for row in rows:
        billed = date.fromisoformat(row["billing_date"])
        if billed not in valid or (
            query and not any(query in str(row.get(field) or "").casefold() for field in DIMENSIONS[:7])
        ):
            continue
        amount = row["pretax_amount"]
        if start <= billed <= end:
            lines += 1
            for field in source:
                value = row.get(field)
                if value is None:
                    source[field] = None
                elif source[field] is not None:
                    source[field] += value
        origin = row.get("service_start", billed)
        duration = 1
        subscription = row["subscription_type"] == "Subscription" and amount > 0
        if subscription:
            period = ((row["service_end"] - origin).days if "service_end" in row else
                      service_days(billed, row["service_period"], row["service_period_unit"]))
            if not period and start <= billed <= end:
                unallocated += 1
            duration = period or 1
        for offset, left, right in ((0, start, end), (2, prior, prior_end)):
            # Booking and service belong to independent windows, even across years.
            if left <= billed <= right:
                if temporal:
                    groups[bucket(dimension, start + (billed-left))][offset] += amount
                else:
                    for label, fraction in weights(row, dimension, matchers):
                        groups[label][offset] += amount * fraction
            lo = max(origin, left)
            settled = row.get("settled")
            hi = min((settled or origin + duration*DAY)-DAY, right)
            if hi < lo:
                continue
            accrued = allocation(amount, origin, duration, lo, hi, settled)
            if not offset:
                if billed < start:
                    carried += accrued
                if subscription:
                    if "service_start" in row:
                        confirmed += 1
                    else:
                        estimated += 1
                if row.get("discount") is None:
                    savings = None
                elif savings is not None:
                    savings += allocation(row["discount"], origin, duration, lo, hi, settled)
            if temporal:
                for i in range((hi - lo).days + 1):
                    stamp = lo + i * DAY
                    label = bucket(dimension, start + (stamp - left))
                    groups[label][offset+1] += allocation(amount, origin, duration, stamp, stamp, settled)
            else:
                for label, fraction in weights(row, dimension, matchers):
                    groups[label][offset+1] += accrued * fraction

    def missing(left):
        return [left + i * DAY for i in range(span) if left + i * DAY not in valid]

    gaps = missing(start)
    previous_gaps = missing(prior)
    result = []
    for name, (charged, accrued, base, base_accrued) in groups.items():
        result.append(dict(name=name, charged=charged, accrued=accrued, base=base, base_accrued=base_accrued))
    if temporal:
        result.sort(key=lambda r: r["name"])
    return {
        "rows": result,
        "gaps": gaps,
        "previous_gaps": previous_gaps,
        "unknown": unallocated,
        "estimated": estimated,
        "confirmed": confirmed,
        "accrued_discount": savings if groups else None,
        "source": source if lines else {k: None for k in source},
        "lines": lines,
        "carried": carried,
        "start": start,
        "end": end,
        "prior": prior,
        "prior_end": prior_end,
        **{field: sum((r[field] for r in result), ZERO) for field in ("charged", "accrued", "base", "base_accrued")},
    }
