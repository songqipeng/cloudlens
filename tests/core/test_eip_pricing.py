import json
from decimal import Decimal as D
from unittest.mock import Mock

import pytest

from cloudlens.core.services.eip_pricing import attributes, compare_days, daily, fixed

HK = "cn-hongkong"


def test_tiers():
    assert fixed(HK, 5, 1) == D("4.80")
    assert fixed(HK, 6, 1) == D("8.16")
    assert fixed(HK, 200, 29) == 19140
    with pytest.raises(ValueError):
        fixed(HK, 0, 30)


def test_blended_break_even_on_reconciled_dates_only():
    rows = {"a": [("1", ".7"), ("1", "0")], "b": [("8", "4.3")], "c": [("0", "0")]}
    r = compare_days(HK, 5, list("abcd"), rows, {"a": D(".7"), "b": D("4.3"), "c": 0})
    assert r["missing"] == ["d"]
    assert r["traffic"] == 5 and r["gb"] == 10 and r["rate"] == D(".5")
    assert r["threshold"] == D("28.8") and r["threshold30"] == 288
    assert r["difference"] == D("9.4")


@pytest.mark.parametrize("lines", [None, [], [("1", "2")], [("NaN", "1")], [("-1", "1")], [("0", "1")]])
def test_bad_or_unmatched_usage_is_unknown(lines):
    r = compare_days(HK, 5, ["a"], {"a": lines}, {"a": 1})
    assert r["matched"] == 0 and r["gb"] is r["fixed"] is r["difference"] is None


def test_free_traffic_has_no_linear_threshold():
    r = compare_days(HK, 5, ["a"], {"a": [("4", "0")]}, {"a": 0})
    assert r["gb"] == 4 and r["traffic"] == 0
    assert r["threshold"] is r["threshold30"] is None


def test_daily_isolates_instances_and_invalid_units():
    day = "2026-12-02"
    row = dict(
        InstanceID="eip-a;other",
        ProductCode="cdt",
        ProductType="cdtinternet",
        Currency="CNY",
        BillingDate=day,
        BillingItem="弹性公网IP出方向流量费",
        Item="PayAsYouGoBill",
        UsageUnit="GB",
        SubscriptionType="PayAsYouGo",
        Usage="1",
        PretaxAmount=".7",
    )
    client = Mock()

    def page(r):
        return json.dumps({"Success": True, "Data": {"TotalCount": 2, "Items": {"Item": [r]}}})

    client.do_action_with_exception.side_effect = [
        page(row),
        page(dict(row, InstanceID="eip-b", UsageUnit="MB")),
        '{"Success":false}',
    ]
    assert daily(client, day) == {"eip-a": [["1", ".7"]], "eip-b": None}
    with pytest.raises(ValueError):
        daily(client, day)


def test_standalone_only():
    client = Mock()
    row = dict(
        AllocationId="eip-a",
        ISP="BGP",
        ChargeType="PostPaid",
        InternetChargeType="PayByTraffic",
        Status="InUse",
        Bandwidth="5",
    )
    for change, expected in [
        ({}, (5, "InUse", None)),
        ({"BandwidthPackageId": "shared"}, None),
        ({"InternetChargeType": "PayByBandwidth"}, None),
        ({"AllocationId": "eip-b"}, None),
    ]:
        client.do_action_with_exception.return_value = json.dumps(
            {"EipAddresses": {"EipAddress": [dict(row, **change)]}}
        )
        assert attributes(client, "eip-a") == expected
