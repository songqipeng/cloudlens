"""Match paid Aliyun renewal suborders to subscription charges, without changing alerts."""

import json
import logging
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Shanghai")
logger = logging.getLogger(__name__)


def local_time(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Missing order timezone")
    return stamp.astimezone(TZ)


def paid_renewal(row, day):
    return (row.get("OrderType") == "Renew" and row.get("PaymentStatus") == "Paid"
            and row.get("Currency") == "CNY" and row.get("SubscriptionType") == "Subscription"
            and local_time(row["PaymentTime"]).date() == day)


def normalize(parent, children, day):
    if not paid_renewal(parent, day) or not children:
        return []
    if sum(Decimal(str(r["PretaxAmount"])) for r in children) != Decimal(str(parent["PretaxAmount"])):
        return []
    rows = []
    for child in children:
        if (not paid_renewal(child, day) or child["OrderId"] != parent["OrderId"]
                or child["ProductCode"] != parent["ProductCode"]):
            continue
        ids = child["InstanceIDs"]
        if isinstance(ids, str):
            ids = json.loads(ids)
        if not isinstance(ids, list) or len(ids) != 1 or not ids[0] or Decimal(str(child["PretaxAmount"])) <= 0:
            continue
        rows.append(dict(parent=str(parent["OrderId"]), sub=str(child["SubOrderId"]),
                         instance=ids[0], product=child["ProductCode"], amount=str(child["PretaxAmount"]),
                         paid=local_time(child["PaymentTime"]).strftime("%H:%M:%S"),
                         start=str(local_time(child["UsageStartTime"]).date()) if child.get("UsageStartTime") else None,
                         end=str(local_time(child["UsageEndTime"]).date()) if child.get("UsageEndTime") else None))
    return rows


def fetch(config, day, purchases=False):
    from aliyunsdkbssopenapi.request.v20171214.QueryOrdersRequest import QueryOrdersRequest
    from aliyunsdkbssopenapi.request.v20171214.GetOrderDetailRequest import GetOrderDetailRequest
    from cloudlens.core.bill_fetcher import BillFetcher

    client = BillFetcher(config.access_key_id, config.access_key_secret).client

    def read(req):
        result = json.loads(client.do_action_with_exception(req))
        if result.get("Code") != "Success":
            raise ValueError("Order lookup failed")
        return result["Data"]

    midnight = datetime.combine(day, datetime.min.time(), TZ).astimezone(timezone.utc)
    orders = {}
    for page in range(1, 11):
        req = QueryOrdersRequest()
        req.set_CreateTimeStart(midnight.strftime("%Y-%m-%dT%H:%M:%SZ"))
        req.set_CreateTimeEnd((midnight + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        req.set_PageNum(page)
        req.set_PageSize(50)
        data = read(req)
        for order in data["OrderList"]["Order"]:
            orders[order["OrderId"]] = order
        if len(orders) == int(data["TotalCount"]):
            break
    else:
        raise ValueError("Incomplete order pages")
    result = []
    for order in orders.values():
        if purchases:
            if (order.get("OrderType") not in ("New","Upgrade") or order.get("PaymentStatus")!="Paid"
                    or order.get("Currency")!="CNY" or order.get("SubscriptionType")!="Subscription"
                    or local_time(order["PaymentTime"]).date()!=day):
                continue
            req = GetOrderDetailRequest()
            req.set_OrderId(order["OrderId"])
            children = read(req)["OrderList"]["Order"]
            entry = purchase_period(order, children)
            if entry:
                from .finance import fingerprint
                entry["record"]=fingerprint(order["OrderId"])
                result.append(entry)
        elif paid_renewal(order, day):
            req = GetOrderDetailRequest()
            req.set_OrderId(order["OrderId"])
            result.extend(normalize(order, read(req)["OrderList"]["Order"], day))
    return result


def match(bills, details):
    def key(row):
        return row["product"], row["instance"], Decimal(str(row["amount"]))
    charges = Counter(map(key, bills))
    orders = Counter(map(key, details))
    ids = Counter(r["sub"] for r in details)
    matched = [r for r in details if charges[key(r)] == orders[key(r)] == ids[r["sub"]] == 1]
    if not matched:
        return None
    instances = {r["instance"] for r in matched}
    parents = {r["parent"] for r in matched}
    batch = len({(r["parent"], r["instance"]) for r in matched}) > len(parents)
    label = "批量续订" if batch else "多笔续订" if len(matched) > 1 else "续订"
    total = sum(Decimal(r["amount"]) for r in matched)
    products = Counter(r["product"] for r in matched)
    text = f"{label}：已核对 {len(parents)} 笔已付款主订单、{len(matched)} 笔续订子订单，税前 ¥{total:,.2f}"
    return dict(label=label, summary=text, orders=len(parents), count=len(matched), instances=len(instances),
                amount=total, products=dict(products), batch=batch, bill_count=len(bills),
                lines=[{k: r[k] for k in ("instance","product","paid","start","end","amount")} for r in matched])


def evidence(db, scope, day, config):
    from cloudlens.core.cache import CacheManager

    if not config or config.provider != "aliyun":
        return None
    try:
        day = date.fromisoformat(str(day))
        bills = db.query("""SELECT product_code product, instance_id instance, pretax_amount amount
            FROM bill_items WHERE account_id=%s AND billing_date=%s AND currency='CNY'
            AND subscription_type='Subscription' AND item='SubscriptionOrder' AND pretax_amount>0""",
            (scope, str(day)))
        if not bills:
            return None
        suffix = sha256(config.access_key_id.encode()).hexdigest()[:16]
        key = f"renew_orders_{day}_{suffix}"
        cache = CacheManager(ttl_seconds=3600 if (datetime.now(TZ).date()-day).days < 3 else 30*86400)
        details = cache.get(key, config.name)
        if details is None:
            details = fetch(config, day)
            cache.set(key, config.name, details)
        finding = match(bills, details)
        if finding:
            db.execute("""INSERT INTO billing_renewal_periods(account_id,day,details) VALUES(%s,%s,%s)
                ON DUPLICATE KEY UPDATE details=VALUES(details)""", (scope, day, json.dumps(details)))
        return finding
    except Exception as exc:
        logger.warning("Order evidence unavailable on %s: %s", day, type(exc).__name__)
        return None


def spike_reason(db, scope, day, config, cost, baseline):
    """Only promote a renewal when even subtracting all prior orders explains half the rise."""
    finding = evidence(db, scope, day, config)
    if not finding:
        return "近七日均值对比"
    prior = db.query_one("""SELECT COALESCE(SUM(pretax_amount),0) amount FROM bill_items
        WHERE account_id=%s AND currency='CNY' AND item='SubscriptionOrder' AND pretax_amount>0
        AND billing_date>=%s AND billing_date<%s""",
        (scope, str(day-timedelta(days=7)), str(day)))
    contribution = finding["amount"] - Decimal(str(prior["amount"])) / 7
    increase = Decimal(str(cost)) - Decimal(str(baseline))
    if increase > 0 and contribution >= increase / 2:
        return finding["summary"]
    return "上涨主因待核查；同期有" + finding["summary"]


def attach_periods(rows, config, db, scope):
    """Use only uniquely matched paid orders. Never call a cloud API from a dashboard read."""
    from collections import defaultdict
    from cloudlens.core.cache import CacheManager

    by_day = defaultdict(list)
    for row in rows:
        if (row.get("item") == "SubscriptionOrder" and row["subscription_type"] == "Subscription"
                and row["pretax_amount"] > 0):
            by_day[row["billing_date"]].append(row)
    stored = {str(r["day"]): r["details"] for r in db.query(
        "SELECT day,details FROM billing_renewal_periods WHERE account_id=%s", (scope,)
    )}
    cache = CacheManager()
    suffix = sha256(config.access_key_id.encode()).hexdigest()[:16]
    for day, charges in by_day.items():
        details = stored.get(day)
        if isinstance(details, str):
            details = json.loads(details)
        if not details:
            details = cache.get(f"renew_orders_{day}_{suffix}", config.name)
        if not details:
            continue
        bills = [dict(product=r["product_code"], instance=r["instance_id"], amount=r["pretax_amount"])
                 for r in charges]
        finding = match(bills, details)
        if not finding:
            continue
        index = {(r["product_code"], r["instance_id"], r["pretax_amount"]): r for r in charges}
        for line in finding["lines"]:
            row = index[line["product"], line["instance"], Decimal(line["amount"])]
            row["payment_time"] = line["paid"]
            if line["start"] and line["end"]:
                start, end = map(date.fromisoformat, (line["start"], line["end"]))
                if start >= date.fromisoformat(day) and 0 < (end-start).days <= 3660:
                    row["service_start"], row["service_end"] = start, end


def purchase_period(order, children):
    """Apply a net upgrade only if one instance and one positive service interval reconcile."""
    amount=Decimal(str(order["PretaxAmount"]))
    if amount<=0 or sum(Decimal(str(c["PretaxAmount"])) for c in children)!=amount:
        return None
    periods=set()
    ids=set()
    for child in children:
        raw=child.get("InstanceIDs") or []
        ids.update(json.loads(raw) if isinstance(raw,str) else raw)
        if Decimal(str(child["PretaxAmount"]))>0:
            if not child.get("UsageStartTime") or not child.get("UsageEndTime"):
                return None
            periods.add((local_time(child["UsageStartTime"]).date(),local_time(child["UsageEndTime"]).date()))
    if len(ids)!=1 or len(periods)!=1:
        return None
    start,end=periods.pop()
    return dict(product=order["ProductCode"],instance=ids.pop(),day=str(local_time(order["PaymentTime"]).date()),
                amount=str(amount),start=str(start),end=str(end),item="SubscriptionOrder")
