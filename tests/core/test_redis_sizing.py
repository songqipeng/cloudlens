import json
from decimal import Decimal
from unittest.mock import Mock

from cloudlens.core.services.redis_sizing import candidates, evaluate, quote

CURRENT = dict(InstanceId="r-test", Capacity=4096, Connections=20000, ZoneId="cn-hongkong-d", EngineVersion="7.0")
TARGET = dict(sku="redis.shard.mid.ce", memory=2048, connections=10000, bandwidth=96, qps=100000)


def test_only_matching_ha_family():
    item = dict(InstanceClass=TARGET["sku"], Capacity=2048, InstanceClassRemark="2G(QPS:100000 Connections:10000)")
    group = dict(
        ZoneId=CURRENT["ZoneId"],
        Engine="redis",
        Version="7.0",
        EditionType="Community",
        Architecture="non_cluster",
        SupportedNodeType="1",
        items=[item],
    )
    assert candidates({"AvailableZones": [group]}, CURRENT) == [TARGET]
    for field, value in [
        ("Architecture", "cluster"),
        ("ZoneId", "other"),
        ("Version", "6.0"),
        ("EditionType", "other"),
    ]:
        assert candidates({"AvailableZones": [{**group, field: value}]}, CURRENT) == []


def test_bandwidth_overrides_memory_and_missing_metrics_block():
    metrics = {
        k: dict(peak=v, hours=168)
        for k, v in dict(
            CpuUsage=21, MemoryUsage=2, ConnectionUsage=6, UsedQPS=44000, IntranetIn=1000, IntranetOut=80 * 1024**2
        ).items()
    }
    result = evaluate(CURRENT, TARGET, metrics)
    assert result["risk"] == ["bandwidth"]
    assert result["ratios"]["connections"] == 12
    metrics["IntranetOut"]["peak"] = 0
    assert not evaluate(CURRENT, TARGET, metrics)["risk"]
    metrics["UsedQPS"]["hours"] = 167
    assert evaluate(CURRENT, TARGET, metrics)["risk"] == ["missing"]


def test_read_only_change_credit_not_monthly_price():
    client = Mock()
    client.do_action_with_exception.return_value = json.dumps(dict(Order=dict(Currency="CNY", TradeAmount=-10)))
    assert quote(client, CURRENT, TARGET["sku"]) is None
    assert quote(client, CURRENT, TARGET["sku"], True) == Decimal(-10)
    for call in client.do_action_with_exception.call_args_list:
        assert call.args[0].get_action_name() == "DescribePrice"


def history():
    from cloudlens.core.services.resource_review import RULES

    return {
        days: {name: dict(status="complete", samples=days * 24, peak=0) for name in RULES["kvstore"][1]}
        for days in (7, 30, 90)
    }


def test_long_window_directional_peaks_override_quiet_week():
    from cloudlens.core.services.redis_sizing import assess_windows, recommend

    for direction in ("IntranetIn", "IntranetOut"):
        data = history()
        data[90][direction]["peak"] = 209.35 * 1024**2
        data[90][direction + "Ratio"]["peak"] = 104.68
        choice = dict(TARGET, monthly=100, settlement=-20)
        report = assess_windows(CURRENT, 200, data, [choice])
        assert report["minimum_mbps"] == 262 and report["blocked"]
        assert report["risks"] == ["bandwidth"]
        assert choice["ratios"]["bandwidth"] > 200
        assert recommend([choice]) is None


def test_recommendation_requires_complete_samples_positive_diff_and_settlement():
    from cloudlens.core.services.redis_sizing import assess_windows, recommend

    data = history()
    choices = [dict(TARGET, monthly=20, settlement=-5), dict(TARGET, sku="smaller", monthly=50, settlement=0)]
    report = assess_windows(CURRENT, 200, data, choices)
    assert not report["blocked"] and recommend(choices) == "smaller"
    choices[1]["settlement"] = 1
    assert recommend(choices) == TARGET["sku"]
    choices[0]["monthly"] = 0
    assert not recommend(choices)
    choices[0]["monthly"] = 20
    choices[0]["settlement"] = None
    assert not recommend(choices)
    choices[0]["settlement"] = 0
    data[30]["IntranetOut"]["samples"] = 719
    report = assess_windows(CURRENT, 200, data, choices)
    assert report["blocked"] and report["minimum_mbps"] is None
    assert not recommend(choices) and "ratios" not in choices[0]


def test_capacity_thresholds_exclude_equal_limits():
    from cloudlens.core.services.redis_sizing import assess_windows

    for key, peak, risk in [
        ("MemoryUsage", 40, "memory"),
        ("ConnectionUsage", 40, "connections"),
        ("UsedQPS", 80000, "qps"),
        ("CpuUsage", 30, "cpu"),
        ("IntranetInRatio", 80, "bandwidth"),
    ]:
        data = history()
        data[30][key]["peak"] = peak
        choice = TARGET.copy()
        assess_windows(CURRENT, 200, data, [choice])
        assert choice["risk"] == [risk]


def test_overlimit_ratio_is_preserved_by_scan():
    from datetime import datetime, timezone

    from cloudlens.core.services.resource_review import sample

    cms = Mock()
    cms.get_metric_statistics.return_value = [dict(instanceId="r", timestamp=0, Average=1, Maximum=105)]
    result = sample(cms, "kvstore", ["r"], datetime.fromtimestamp(0, timezone.utc))["r"]
    assert result["IntranetOutRatio"]["peak"] == 105
    assert result["CpuUsage"]["hours"] == 0


def test_legacy_redis_does_not_treat_missing_or_busy_as_idle():
    from cloudlens.resource_modules.redis_analyzer import RedisAnalyzer

    metrics = {
        "CPU利用率": 0,
        "CPU利用率峰值": 1,
        "内存利用率峰值": 2,
        "连接数使用率峰值": 1,
        "入带宽占用峰值": 0,
        "出带宽占用峰值": 0,
        "内网入流量峰值": 0,
        "内网出流量峰值": 0,
        "每秒查询数峰值": 0,
        "已使用内存": 10,
    }
    assert RedisAnalyzer.is_redis_idle(None, metrics)
    assert not RedisAnalyzer.is_redis_idle(None, {})
    for k in ("每秒查询数峰值", "出带宽占用峰值", "连接数使用率峰值"):
        assert not RedisAnalyzer.is_redis_idle(None, {**metrics, k: 90})


def test_recheck_during_quote_and_missing_bandwidth(monkeypatch):
    from datetime import date
    from types import SimpleNamespace

    import aliyunsdkcore.client

    from cloudlens.core.services import redis_bandwidth
    from cloudlens.core.services import redis_sizing as sizing

    x = dict(
        CURRENT,
        RegionId="cn-hongkong",
        ArchitectureType="standard",
        NodeType="double",
        ChargeType="PrePaid",
        InstanceStatus="Normal",
        ZoneType="singlezone",
        Engine="Redis",
        ShardCount=1,
        InstanceClass="redis.shard.large.ce",
        HasRenewChangeOrder=False,
        Bandwidth=96,
    )
    client = Mock()
    monkeypatch.setattr(aliyunsdkcore.client, "AcsClient", lambda *args: client)
    monkeypatch.setattr(sizing, "observe", lambda *args: history())
    monkeypatch.setattr(sizing, "candidates", lambda *args: [dict(TARGET)])
    monkeypatch.setattr(
        sizing, "quote", lambda c, x, sku, change=False: -1 if change else 100 if sku == TARGET["sku"] else 200
    )
    monkeypatch.setattr(redis_bandwidth, "assess", lambda *args: None)
    config = SimpleNamespace(access_key_id="test", access_key_secret="test")
    attr = json.dumps(dict(Instances=dict(DBInstanceAttribute=[x])))
    for latest in [200, 250]:
        client.do_action_with_exception.side_effect = [
            attr,
            '{"IntranetBandwidth":200}',
            "{}",
            attr,
            json.dumps(dict(IntranetBandwidth=latest)),
        ]
        result = sizing.compare(config, dict(instance=x["InstanceId"], region="中国香港"), date(2026, 12, 19))
        if latest == 200:
            assert result["choices"][0]["risk"] == ["missing30"] and not result["recommended"]
        else:
            assert result == {"reason": "changed"}
