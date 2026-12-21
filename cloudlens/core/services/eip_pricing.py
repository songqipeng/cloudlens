"""Read-only EIP scenarios using verified, itemized CDT charges."""

import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256

from cloudlens.core.bill_sync import TZ
from cloudlens.core.services.metric_series import collect

# Aliyun public cloud BGP rate card, CNY per Mbps per day.
SOURCE = "https://help.aliyun.com/zh/eip/pay-as-you-go/"
RATES = {
    name: (Decimal("0.96"), Decimal("3.36"))
    for name in (
        "cn-hongkong",
        "cn-beijing",
        "cn-zhangjiakou",
        "cn-wulanchabu",
        "cn-huhehaote",
        "cn-hangzhou",
        "cn-shanghai",
        "cn-shenzhen",
        "cn-heyuan",
        "cn-guangzhou",
        "cn-chengdu",
        "ap-southeast-1",
        "ap-southeast-3",
        "ap-southeast-5",
        "us-west-1",
        "us-east-1",
        "eu-west-1",
        "eu-central-1",
    )
}
RATES.update({"cn-qingdao": (Decimal("0.72"), Decimal("3.12")), "ap-northeast-1": (Decimal("1.152"), Decimal("3.84"))})
DAY = timedelta(days=1)


def fixed(region, mbps, days):
    first, extra = RATES[region]
    if mbps <= 0 or days <= 0:
        raise ValueError("Positive bandwidth and days required")
    return days * (min(5, mbps) * first + max(0, mbps - 5) * extra)


def daily(client, day):
    from aliyunsdkbssopenapi.request.v20171214.QueryInstanceBillRequest import QueryInstanceBillRequest

    result = {}
    total = None
    count = 0
    for page in range(1, 101):
        req = QueryInstanceBillRequest()
        req.set_BillingCycle(day[:7])
        req.set_BillingDate(day)
        req.set_ProductCode("cdt")
        req.set_Granularity("DAILY")
        req.set_SubscriptionType("PayAsYouGo")
        req.set_IsBillingItem(True)
        req.set_PageSize(100)
        req.set_PageNum(page)
        response = json.loads(client.do_action_with_exception(req), parse_float=Decimal)
        if response.get("Success") is not True:
            raise ValueError("CDT query failed")
        data = response["Data"]
        if total is None:
            total = int(data["TotalCount"])
        batch = data["Items"]["Item"]
        count += len(batch)
        if total != int(data["TotalCount"]) or count > total:
            raise ValueError("CDT page count changed")
        for r in batch:
            iid = r["InstanceID"].split(";")[0]
            if not iid.startswith("eip-"):
                continue
            if (
                r["ProductCode"] != "cdt"
                or r["ProductType"] != "cdtinternet"
                or r["Currency"] != "CNY"
                or r["BillingDate"] != day
                or r["BillingItem"] != "弹性公网IP出方向流量费"
                or r["Item"] != "PayAsYouGoBill"
                or r["UsageUnit"] != "GB"
                or r["SubscriptionType"] != "PayAsYouGo"
            ):
                result[iid] = None
                continue
            if result.get(iid, []) is not None:
                result.setdefault(iid, []).append([str(r["Usage"]), str(r["PretaxAmount"])])
        if count == total:
            return result
        if not batch:
            break
    raise ValueError("Incomplete CDT pages")


def compare_days(region, mbps, days, lines, ledger):
    gb = amount = Decimal(0)
    missing = []
    for day in days:
        rows = lines.get(day)
        try:
            pairs = [(Decimal(u), Decimal(c)) for u, c in rows or []]
            cost = sum(c for _, c in pairs)
            if (
                not pairs
                or any(not n.is_finite() or n < 0 for pair in pairs for n in pair)
                or any(u == 0 and c > 0 for u, c in pairs)
                or ledger.get(day) != cost
            ):
                missing.append(day)
                continue
            gb += sum(u for u, _ in pairs)
            amount += cost
        except (TypeError, ValueError, ArithmeticError):
            missing.append(day)
    matched = len(days) - len(missing)
    rate = amount / gb if gb > 0 and amount > 0 else None
    flat = fixed(region, mbps, matched) if matched else None
    return dict(
        matched=matched,
        missing=missing,
        gb=gb if matched else None,
        traffic=amount if matched else None,
        fixed=flat,
        rate=rate,
        threshold=flat / rate if rate else None,
        difference=flat - amount if flat is not None else None,
        threshold30=fixed(region, mbps, 30) / rate if rate else None,
    )


def attributes(client, iid):
    from aliyunsdkvpc.request.v20160428.DescribeEipAddressesRequest import DescribeEipAddressesRequest

    req = DescribeEipAddressesRequest()
    req.set_AllocationId(iid)
    rows = json.loads(client.do_action_with_exception(req))["EipAddresses"]["EipAddress"]
    if len(rows) != 1 or rows[0].get("AllocationId") != iid:
        return None
    r = rows[0]
    if (
        r.get("ISP") != "BGP"
        or r.get("ChargeType") != "PostPaid"
        or r.get("BandwidthPackageId")
        or r.get("InternetChargeType") != "PayByTraffic"
        or r.get("Status") not in ("InUse", "Available")
    ):
        return None
    return int(r["Bandwidth"]), r["Status"], r.get("InstanceId")


def compare(config, asset, through):
    from aliyunsdkcore.client import AcsClient

    from cloudlens.core.bill_fetcher import BillFetcher
    from cloudlens.core.billing.analysis import reconcile
    from cloudlens.core.cache import CacheManager
    from cloudlens.core.database import DatabaseFactory
    from cloudlens.core.framework_contract.parser import REGION_ALIASES
    from cloudlens.core.monitor import CloudMonitor

    iid = asset["instance"]
    region = next((a[1] for a in REGION_ALIASES.values() if asset["region"] in a), asset["region"])
    if region not in RATES:
        return {"reason": "region"}
    vpc = AcsClient(config.access_key_id, config.access_key_secret, region)
    current = attributes(vpc, iid)
    if not current or current[0] <= 0:
        return {"reason": "scope"}
    mbps = current[0]
    db = DatabaseFactory.create_adapter("mysql")
    key = f"{config.access_key_id[:10]}-{config.name}"
    valid, _ = reconcile(db, key, datetime.now(TZ).date())
    dates = [through - n * DAY for n in reversed(range(30))]
    costs = db.query(
        """SELECT billing_date, SUM(pretax_amount) AS cost FROM bill_items
        WHERE account_id=%s AND product_code='cdt' AND currency='CNY'
        AND SUBSTRING_INDEX(instance_id,';',1)=%s AND billing_date BETWEEN %s AND %s
        GROUP BY billing_date""",
        (key, iid, str(dates[0]), str(through)),
    )
    ledger = {str(r["billing_date"]): r["cost"] for r in costs if date.fromisoformat(str(r["billing_date"])) in valid}
    cache = CacheManager(ttl_seconds=86400)
    client = BillFetcher(config.access_key_id, config.access_key_secret).client
    scope = sha256(config.access_key_id.encode()).hexdigest()[:20]
    lines = {}
    for day in ledger:
        tag = f"eip_cdt_{scope}_{day}"
        try:
            data = cache.get(tag, config.name)
            if data is None:
                data = daily(client, day)
                cache.set(tag, config.name, data)
            lines[day] = data.get(iid)
        except Exception:
            continue
    report = compare_days(region, mbps, list(map(str, dates)), lines, ledger)
    monitor = CloudMonitor(config)
    end = datetime.combine(through + DAY, datetime.min.time(), TZ)
    history = CacheManager(ttl_seconds=100 * 86400)
    windows = {
        n: collect(
            monitor.client,
            history,
            config.name,
            config.access_key_id,
            region,
            "acs_vpc_eip",
            "net_tx.rate",
            "instanceId",
            iid,
            end,
            n,
        )
        for n in (90, 30, 7)
    }
    if attributes(vpc, iid) != current:
        return {"reason": "changed"}
    risk = any((v["peak"] or 0) >= mbps * 800000 for v in windows.values())
    incomplete = any(v["status"] != "complete" for v in windows.values())
    review = (
        not risk
        and not incomplete
        and not report["missing"]
        and current[1] == "InUse"
        and report["difference"] is not None
        and report["difference"] < 0
    )
    return dict(
        **report,
        region=region,
        mbps=mbps,
        through=str(through),
        windows=windows,
        rates=RATES[region],
        source=SOURCE,
        risk=risk,
        incomplete=incomplete,
        review=review,
    )
