from decimal import Decimal

from cloudlens.core.services.ecs_sizing import available, compute_price, evaluate, options, peak

CURRENT = dict(cpu=4, memory=32768, spec="ecs.test.xlarge")
SKU = "ecs.test.large"
TARGET = dict(cpu=2, ram=16384, sku=SKU, rx=1000, tx=1000)


def test_only_smaller_same_family_available_in_zone():
    group = dict(
        Type="InstanceType",
        SupportedResources={
            "SupportedResource": [
                dict(Value=SKU, Status="Available", StatusCategory="WithStock"),
                dict(Value="sold", Status="Available", StatusCategory="WithoutStock"),
            ]
        },
    )
    zone = dict(ZoneId="a", Status="Available", AvailableResources={"AvailableResource": [group]})
    response = {"AvailableZones": {"AvailableZone": [zone]}}
    assert available(response, "a") == {SKU}
    assert not available(response, "b")
    item = dict(InstanceTypeId=SKU, CpuCoreCount=2, MemorySize=16, InstanceBandwidthRx=1000, InstanceBandwidthTx=1000)
    assert options(CURRENT, [item, dict(item, InstanceTypeId="ecs.other.large")], {SKU, "ecs.other.large"}) == [TARGET]
    assert options(CURRENT, [item], set()) == []


def test_compute_price_ignores_disks_and_rejects_ambiguous_components():
    lines = [
        dict(Resource="disk", TradePrice=20),
        dict(
            Resource="instanceType", TradePrice=312.68, Attributes={"Attribute": [dict(Code="InstanceType", Value=SKU)]}
        ),
    ]
    payload = {"PriceInfo": {"Price": {"Currency": "CNY", "DetailInfos": {"DetailInfo": lines}}}}
    assert compute_price(payload, SKU) == Decimal("312.68")
    assert compute_price(payload, "other") is None
    lines.append(lines[1])
    assert compute_price(payload, SKU) is None


def test_hourly_coverage_requires_distinct_full_hours():
    points = [dict(instanceId="i", Maximum=20, timestamp=-3600000 * n) for n in range(720)]
    assert peak(points, "i", 0, True)["peak"] == 20
    points[-1] = points[0]
    assert peak(points, "i", 0, True) == dict(hours=719, peak=None)
    assert peak(points, "other", 0, True)["hours"] == 0


def test_projected_capacity_and_price_blockers():
    stats = {
        k: dict(peak=10)
        for k in ("cpu", "ram", "read", "write", "rx", "tx", "read_pct", "write_pct", "net_in_pct", "net_out_pct")
    }
    result = evaluate(CURRENT, TARGET, stats, Decimal("625.36"), Decimal("312.68"))
    assert not result["risks"] and result["annual"] == Decimal("3752.16")
    stats["cpu"]["peak"] = 40
    stats["ram"]["peak"] = 71.44
    stats["rx"]["peak"] = 800000
    stats["write"]["peak"] = None
    result = evaluate(CURRENT, TARGET, stats, None, None)
    assert set(result["risks"]) == {"ram", "cpu", "rx", "missing", "price"}
    assert result["annual"] is None


def test_io_pressure_blocks_a_cheaper_renewal():
    from cloudlens.core.services.ecs_sizing import METRICS
    from cloudlens.core.services.utilization import IO_METRICS

    for key in IO_METRICS:
        stats = {k: dict(peak=1) for k in METRICS}
        stats[key]["peak"] = 40
        result = evaluate(CURRENT, TARGET, stats, Decimal("200"), Decimal("100"))
        assert result["risks"] == [key] and result["ratios"][key] == 80
        del stats[key]
        assert evaluate(CURRENT, TARGET, stats, 200, 100)["risks"] == ["missing"]
