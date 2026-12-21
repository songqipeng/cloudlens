"""Read-only RDS comparisons. Never infer a cloud disk's IOPS ceiling from its size."""

import json
import re
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from math import isfinite

from cloudlens.core.bill_sync import TZ
from cloudlens.core.services.metric_series import collect

METRICS = dict(
    cpu="CpuUsage", memory="MemoryUsage", connections="ConnectionUsage", iops="IOPSUsage", storage="DiskUsage"
)
WINDOWS = (7, 30, 90)
LIMIT = 80


def positive(value):
    try:
        number = float(value)
        return number if isfinite(number) and number > 0 else None
    except (ValueError, TypeError, OverflowError):
        return None


def candidates(x, available, catalog):
    """Intersect instance-specific options with the same family and unchanged storage."""
    source = x["DBInstanceClass"].split(".")
    if len(source) != 4 or catalog.get("RegionId") != x["RegionId"]:
        return []
    allowed = set()
    for row in available["DBInstanceClasses"]:
        limits = row.get("DBInstanceStorageRange") or {}
        low, high, step = (positive(limits.get(key)) for key in ("MinValue", "MaxValue", "Step"))
        size = x["DBInstanceStorage"]
        if low and high and step and low <= size <= high and (size - low) % step == 0:
            allowed.add(row["DBInstanceClass"])
    result = {}
    for row in catalog["Items"]:
        sku = row["ClassCode"]
        parts = sku.split(".")
        if (
            sku not in allowed
            or len(parts) != 4
            or parts[:2] != source[:2]
            or parts[3] != source[3]
            or row.get("category") != x["Category"]
            or row.get("storageType") != "Cloud"
        ):
            continue
        match = re.match(r"^\s*(\d+(?:\.\d+)?)\s*GB\b", row.get("MemoryClass") or "")
        cpu = positive(row.get("Cpu"))
        memory = positive(match[1]) if match else None
        if not cpu or not memory or cpu >= int(x["DBInstanceCPU"]) or memory * 1024 > int(x["DBInstanceMemory"]):
            continue
        result[sku] = dict(
            sku=sku,
            cpu=cpu,
            memory=memory,
            connections=positive(row.get("MaxConnections")),
            iops=positive(row.get("MaxIOPS")),
            storage=size,
        )
    return sorted(result.values(), key=lambda c: -c["cpu"])


def evaluate(current, target, windows):
    ratios = {}
    risks = []
    missing = []
    for key in METRICS:
        values = []
        for days in WINDOWS:
            data = windows.get(days, {}).get(key, {})
            peak = data.get("peak")
            if (
                data.get("status") != "complete"
                or data.get("samples") != days * 24
                or not isinstance(peak, (int, float))
                or not 0 <= peak <= 100
            ):
                missing.append(key)
                break
            values.append(peak)
        if len(values) != len(WINDOWS):
            continue
        if max(values) >= LIMIT:
            risks.append(key)
        source, limit = positive(current.get(key)), positive(target.get(key))
        if not source or not limit:
            missing.append(key)
            continue
        projected = max(values) * source / limit
        ratios[key] = projected
        if projected >= LIMIT and key not in risks:
            risks.append(key)
    return dict(ratios=ratios, risks=risks, missing=missing)


def quote(query, x, sku):
    try:
        info = query(
            "Price",
            Engine=x["Engine"],
            EngineVersion=x["EngineVersion"],
            DBInstanceClass=sku,
            DBInstanceStorage=x["DBInstanceStorage"],
            DBInstanceStorageType=x["DBInstanceStorageType"],
            ZoneId=x["ZoneId"],
            PayType="Prepaid",
            OrderType="BUY",
            TimeType="Month",
            UsedTime=1,
            Quantity=1,
        )["PriceInfo"]
        amount = Decimal(str(info["TradePrice"]))
        if info["Currency"] == "CNY" and amount.is_finite() and amount > 0:
            return amount
    except (KeyError, InvalidOperation, TypeError, ValueError):
        return None


def compare(config, asset, through):
    from aliyunsdkcore.client import AcsClient
    from aliyunsdkrds.request.v20140815.DescribeAvailableClassesRequest import DescribeAvailableClassesRequest
    from aliyunsdkrds.request.v20140815.DescribeDBInstanceAttributeRequest import DescribeDBInstanceAttributeRequest
    from aliyunsdkrds.request.v20140815.DescribePriceRequest import DescribePriceRequest
    from aliyunsdkrds.request.v20140815.ListClassesRequest import ListClassesRequest

    from cloudlens.core.cache import CacheManager
    from cloudlens.core.framework_contract.parser import REGION_ALIASES
    from cloudlens.core.monitor import CloudMonitor

    region = next((a[1] for a in REGION_ALIASES.values() if asset["region"] in a), asset["region"])
    if not region or not re.fullmatch(r"[a-z]{2}-[a-z0-9-]+", region):
        return {"reason": "region"}
    client = AcsClient(config.access_key_id, config.access_key_secret, region)

    def query(action, **params):
        req = {
            "Price": DescribePriceRequest,
            "Available": DescribeAvailableClassesRequest,
            "Class": ListClassesRequest,
            "Attribute": DescribeDBInstanceAttributeRequest,
        }[action]()
        for key, value in params.items():
            getattr(req, "set_" + key)(value)
        try:
            return json.loads(client.do_action_with_exception(req))
        except Exception:
            if action == "Price":
                return {}
            raise

    iid = asset["instance"]

    def read():
        rows = query("Attribute", DBInstanceId=iid)["Items"]["DBInstanceAttribute"]
        if len(rows) != 1:
            return {}
        return rows[0]

    x = read()
    if (
        x.get("DBInstanceId") != iid
        or x.get("RegionId") != region
        or x.get("DBInstanceStatus") != "Running"
        or x.get("PayType") != "Prepaid"
        or x.get("Engine") != "MySQL"
        or x.get("Category") != "HighAvailability"
        or x.get("DBInstanceStorageType") != "cloud_essd"
    ):
        return {"reason": "scope"}
    current = dict(
        sku=x["DBInstanceClass"],
        cpu=int(x["DBInstanceCPU"]),
        memory=int(x["DBInstanceMemory"]) / 1024,
        connections=positive(x.get("MaxConnections")),
        iops=positive(x.get("MaxIOPS")),
        storage=x["DBInstanceStorage"],
    )
    params = {
        k: x[k] for k in ("DBInstanceId", "Engine", "EngineVersion", "Category", "ZoneId", "DBInstanceStorageType")
    }
    available = query("Available", **params, OrderType="DOWNGRADE")
    catalog = query("Class", DBInstanceId=iid, Engine=x["Engine"], OrderType="DOWNGRADE", CommodityCode="rds")
    choices = candidates(x, available, catalog)
    end = datetime.combine(through + timedelta(days=1), datetime.min.time(), TZ)
    cms = CloudMonitor(config)
    cache = CacheManager(ttl_seconds=100 * 86400)
    windows = {}
    for days in reversed(WINDOWS):
        windows[days] = {
            key: collect(
                cms.client,
                cache,
                config.name,
                config.access_key_id,
                region,
                "acs_rds_dashboard",
                name,
                "instanceId",
                iid,
                end,
                days,
            )
            for key, name in METRICS.items()
        }
    base = quote(query, x, current["sku"])
    for item in choices:
        item.update(evaluate(current, item, windows))
        price = quote(query, x, item["sku"])
        diff = base - price if base and price else None
        item.update(
            price=price,
            monthly=diff,
            annual=diff * 12 if diff is not None else None,
            review=bool(diff and diff > 0 and not item["risks"] and not item["missing"]),
        )
    latest = read()
    if any(
        latest.get(k) != x.get(k)
        for k in (
            *params,
            "DBInstanceClass",
            "DBInstanceStorage",
            "DBInstanceStatus",
            "MaxConnections",
            "MaxIOPS",
            "PayType",
        )
    ):
        return {"reason": "changed"}
    return dict(
        current=current,
        base=base,
        through=through.isoformat(),
        checked=datetime.now(TZ).isoformat(),
        windows=windows,
        choices=choices,
        maintenance=x.get("MaintainTime"),
    )
