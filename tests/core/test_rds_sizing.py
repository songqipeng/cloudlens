from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from cloudlens.core.bill_sync import TZ
from cloudlens.core.services import rds_sizing as sizing
from cloudlens.core.services.resource_review import RULES, classify

SOURCE = dict(cpu=8, memory=16, connections=8000, iops=12000, storage=200)
TARGET = dict(cpu=4, memory=8, connections=4000, iops=6000, storage=200)
SKU = "mysql.n2m.large.2c"


def windows():
    return {d: {k: dict(status="complete", samples=d * 24, peak=5) for k in sizing.METRICS} for d in sizing.WINDOWS}


@pytest.mark.parametrize("key", sizing.METRICS)
def test_capacity_guards_all_windows(key):
    data = windows()
    assert not sizing.evaluate(SOURCE, TARGET, data)["risks"]
    data[90][key]["peak"] = 80 if key == "storage" else 40
    result = sizing.evaluate(SOURCE, TARGET, data)
    assert result["ratios"][key] == 80 and key in result["risks"]
    data[7][key]["samples"] = 167
    assert key in sizing.evaluate(SOURCE, TARGET, data)["missing"]
    data[30][key]["status"] = "partial"
    assert key not in sizing.evaluate(SOURCE, TARGET, data)["ratios"]


def test_actual_iops_peak_visible_without_catalog_limit():
    data = windows()
    data[30]["iops"]["peak"] = 99.8
    result = sizing.evaluate(SOURCE, dict(TARGET, iops=None), data)
    assert result["risks"] == result["missing"] == ["iops"]
    assert "iops" not in result["ratios"]


def test_same_family_storage_and_zone():
    source = dict(
        DBInstanceClass="mysql.n2m.xlarge.2c",
        RegionId="cn-test",
        Category="HighAvailability",
        DBInstanceCPU="8",
        DBInstanceMemory=16384,
        DBInstanceStorage=200,
    )
    item = dict(
        ClassCode=SKU,
        MemoryClass=" 8GB",
        Cpu="4",
        MaxIOPS="N/A",
        MaxConnections="6000",
        storageType="Cloud",
        category="HighAvailability",
    )
    catalog = dict(RegionId="cn-test", Items=[item, dict(item, ClassCode="mysql.other.large.2c")])
    limits = dict(MinValue=20, Step=5, MaxValue=200)
    available = dict(
        DBInstanceClasses=[
            dict(DBInstanceClass=i["ClassCode"], DBInstanceStorageRange=limits) for i in catalog["Items"]
        ]
    )
    result = sizing.candidates(source, available, catalog)
    assert len(result) == 1 and result[0]["sku"] == SKU and result[0]["iops"] is None
    assert not sizing.candidates(source, available, dict(catalog, RegionId="cn-other"))
    for size in (10, 199, 205):
        assert not sizing.candidates(dict(source, DBInstanceStorage=size), available, catalog)


def test_storage_required_for_review():
    values = {name: dict(hours=168, avg=1, peak=2) for name in RULES["rds"][1]}
    assert classify("rds", values) == "low"
    values["DiskUsage"]["peak"] = 80
    assert classify("rds", values) == "active"
    del values["DiskUsage"]
    assert classify("rds", values) == "missing"


def test_only_valid_yuan_month_quotes():
    x = dict(
        Engine="MySQL",
        EngineVersion="8.0",
        DBInstanceStorage=200,
        DBInstanceStorageType="cloud_essd",
        ZoneId="cn-test-a",
    )
    for value, currency in [("NaN", "CNY"), (0, "CNY"), (30, "USD")]:
        assert sizing.quote(Mock(return_value={"PriceInfo": dict(TradePrice=value, Currency=currency)}), x, SKU) is None
    query = Mock(return_value={"PriceInfo": dict(TradePrice=30, Currency="CNY")})
    assert sizing.quote(query, x, SKU) == 30
    assert query.call_args.kwargs["DBInstanceStorage"] == 200
    assert query.call_args.kwargs["OrderType"] == "BUY"


def test_only_fresh_scoped_assets(monkeypatch):
    from web.backend.api.v1 import costs

    config = SimpleNamespace(provider="aliyun", name="a", access_key_id="example")
    monkeypatch.setattr(costs, "get_account", lambda _: config)
    report = {"items": [{"product": "kvstore", "instance": "asset"}]}
    cache = Mock()
    cache.get.return_value = report
    monkeypatch.setattr(costs, "CacheManager", lambda: cache)
    compare = Mock(return_value={"ok": True})
    monkeypatch.setattr(sizing, "compare", compare)
    for age, code in [(3, 409), (1, 404)]:
        report["through"] = str(datetime.now(TZ).date() - timedelta(days=age))
        with pytest.raises(HTTPException) as exc:
            costs.rds_sizing("a", "asset")
        assert exc.value.status_code == code
    compare.assert_not_called()
    report["items"][0]["product"] = "rds"
    assert costs.rds_sizing("a", "asset") == {"data": {"ok": True}}
    compare.assert_called_once()
