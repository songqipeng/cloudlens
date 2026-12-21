from types import SimpleNamespace
from unittest.mock import Mock

from cloudlens.core.framework_contract import SavingsOpportunityScanner
from cloudlens.core.services.utilization import cache_type, observations, save_scan


def test_observations_distinguish_missing_and_zero():
    values = observations(dict(avg_cpu=0, max_cpu=float("nan"), avg_memory=101, avg_intranet_in=0, avg_internet_out=-1))
    assert values["avg_cpu"] == values["avg_network_bps"] == 0
    assert values["max_cpu"] is values["avg_memory"] is None
    assert observations({})["avg_network_bps"] is None
    assert observations(dict(avg_cpu=2, max_cpu=1))["max_cpu"] is None


def test_scan_scope_and_failures():
    cache = Mock()
    config = SimpleNamespace(provider="aliyun", access_key_id="first")
    save_scan(cache, config, "a", 7, [], ["b", "b"], 3)
    saved = cache.set.call_args.kwargs
    assert saved["data"]["failed_regions"] == ["b"]
    assert saved["data"]["skipped"] == 3
    config.access_key_id = "other"
    assert saved["resource_type"] != cache_type(config)


def test_peak_blocks_downsizing_even_with_low_average():
    scan = SavingsOpportunityScanner.__new__(SavingsOpportunityScanner)
    metrics = dict(avg_cpu=0, avg_memory=10, max_cpu=79)
    rows = [dict(instance_id="i", metrics=metrics)]
    assert scan._scan_idle(rows, {"i": 100})[0]["annual_savings"] == 540
    for key in ("max_memory", "max_cpu"):
        metrics[key] = 80
        assert scan._scan_idle(rows, {"i": 100}) == []
        del metrics[key]


def test_zonal_capacity_and_verified_cost():
    from cloudlens.core.services.utilization import size_candidates

    metrics = dict(avg_cpu=1, max_cpu=30, avg_memory=10, max_memory=35, cpu_samples=168, memory_samples=168)
    for key in ("net_in_pct", "net_out_pct", "read_pct", "write_pct"):
        metrics.update({"avg_" + key: 1, "max_" + key: 10, key + "_samples": 168})
    source = dict(
        instance_id="src",
        spec="ecs.g7.xlarge",
        zone="a",
        region="r",
        idle=True,
        charge_type="PostPaid",
        cpu=4,
        memory=16384,
        status="Running",
        metrics=metrics,
    )
    peer = dict(source, instance_id="dst", spec="ecs.g7.large", cpu=2, memory=8192, idle=False)
    rows = [source, peer, dict(peer, instance_id="other", zone="b"), dict(peer, instance_id="dst2")]
    size_candidates(rows, 7)
    plan = source["sizing"]
    assert plan["peers"] == ["dst", "dst2"]
    assert plan["projected_cpu"] == 60 and plan["projected_memory"] == 70
    scan = SavingsOpportunityScanner.__new__(SavingsOpportunityScanner)
    scan.db = Mock()
    scan.db.query_one.return_value = {"n": 30}
    bills = [
        dict(
            instance_id=r["instance_id"], billing_date=str(day), instance_config="规格:" + r["spec"], pretax_amount=cost
        )
        for r, cost in zip(rows, [10, 5, 1, 7])
        if r["zone"] == "a"
        for day in range(30)
    ]
    scan.db.query.return_value = bills
    assert scan.sizing_opportunities("account", [source])[0]["annual_savings"] == 1080
    assert scan.db.query.call_args.args[1][0] == "account"
    scan.db.query_one.return_value = {"n": 29}
    assert not scan.sizing_opportunities("account", [source])
    scan.db.query_one.return_value = {"n": 30}
    bills[0]["instance_config"] = "ecs.g7.xlarge2"
    assert not scan.sizing_opportunities("account", [source])
    metrics["max_memory"] = 40
    size_candidates(rows, 7)
    assert source["sizing"]["reason"] == "no_peer"
    metrics["cpu_samples"] = 167
    size_candidates(rows, 7)
    assert source["sizing"]["reason"] == "metrics"
    metrics["max_cpu"] = 80
    size_candidates(rows, 7)
    assert source["sizing"]["reason"] == "peak"


def test_subscription_not_annualized():
    scan = SavingsOpportunityScanner.__new__(SavingsOpportunityScanner)
    scan.db = Mock()
    items = [dict(instance_id="a", charge_type="PrePaid", sizing={"target": "ecs.g7.large"})]
    scan.db.query.return_value = [
        dict(instance_id="a", billing_date="2026-12-16", amount=950.18),
        dict(instance_id="a", billing_date="2026-12-04", amount=750.14),
    ]
    assert scan.latest_orders("account", items)["a"]["amount"] == 950.18
    assert not scan.sizing_opportunities("account", items)


def test_all_load_dimensions_guard_idle_and_candidates():
    from cloudlens.core.idle_detector import IdleDetector
    from cloudlens.core.services.utilization import LOAD_KEYS, eligible_plan, size_candidates

    detector = IdleDetector()
    m = dict(expected_samples=168, period_days=7, avg_network_bps=10)
    for k in LOAD_KEYS:
        m.update({"avg_" + k: 1, "max_" + k: 10, k + "_samples": 168, k + "_status": "complete"})
    src = dict(
        instance_id="a",
        spec="ecs.g7.xlarge",
        zone="z",
        region="r",
        idle=True,
        charge_type="PostPaid",
        cpu=4,
        memory=16384,
        status="Running",
        metrics=m,
    )
    peer = dict(src, instance_id="b", spec="ecs.g7.large", cpu=2, memory=8192, idle=False)
    assert detector.classify_ecs(m).is_idle
    for key in LOAD_KEYS:
        size_candidates([src, peer], 7)
        assert eligible_plan(src)
        m["max_" + key] = 80
        assert not detector.classify_ecs(m).is_idle
        assert not eligible_plan(src)
        size_candidates([src, peer], 7)
        assert src["sizing"]["reason"] == "peak"
        m["max_" + key] = 40
        size_candidates([src, peer], 7)
        assert "target" not in src["sizing"]
        m["max_" + key] = 10
        m[key + "_samples"] = 167
        assert not detector.classify_ecs(m).is_idle
        size_candidates([src, peer], 7)
        assert src["sizing"]["reason"] == "metrics"
        m[key + "_samples"] = 168
    size_candidates([src, peer], 7)
    assert eligible_plan(src)
    src["idle"] = False
    size_candidates([src, peer], 7)
    assert "sizing" not in src
