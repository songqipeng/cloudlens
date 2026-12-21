from datetime import date
from unittest.mock import Mock

from cloudlens.core.services.renewals import compare, renewal_report

INSTANCE = dict(instance_id="i", name="sample", spec="ecs.g7.xlarge", region="r", cpu=4,
                memory=16384, charge_type="PrePaid", expires_at="2027-01-07T16:00:00+00:00")
ORDER = dict(instance_id="i", day="2026-12-16", period="1", unit="月", code="vm", amount=501,
             gross=1000, billing_item="", cfg="实例规格族:ecs.g7;实例规格:4核 16G", item="SubscriptionOrder")
TERM = dict(code="vm", target="实例", families=["ecs.g7"], duration="1个月,1年", payable=0.5)
CONTRACT = dict(effective_from="2026-05-18", effective_to="2027-05-17",
                rules=dict(pricing_from="2026-10-12", price_terms=[TERM]))


def test_only_matching_compute_lines_flagged():
    def check(**change):
        return compare(dict(ORDER, billing_item="实例") | change, INSTANCE, [CONTRACT])["check"]

    assert check() == "review"
    assert check(billing_item="") == "mixed"
    assert check(amount=500.01) == "within"
    assert check(period="30", unit="天") == "scope"
    assert check(period="1", unit="年") == "review"
    assert check(day="2026-10-11") == "outside"
    assert check(cfg="实例规格:ecs.g7.xlarge2") == "scope"
    assert check(cfg="实例规格族:ecs.g7;实例规格:4核 32G") == "scope"
    assert check(gross=None) == "unknown"


def test_partial_period_and_refund_never_become_reference():
    db = Mock()
    db.query.return_value = [
        dict(ORDER, period="38", unit="天", amount=950),
        dict(ORDER, item="Refund", amount=-400),
        dict(ORDER, day="2026-12-04", amount=750),
    ]
    fleet = {"items": [INSTANCE, dict(INSTANCE, instance_id="other", charge_type="PostPaid")]}
    rows = renewal_report(db, "scope", fleet, [CONTRACT], date(2026, 12, 18))
    assert len(rows) == 1
    assert rows[0]["days"] == 21
    assert rows[0]["amount"] == 950 and rows[0]["refund"] == -400
    assert rows[0]["reference"] == 750
    assert db.query.call_args.args[1] == ("scope", "2025-12-18", "2026-12-18", "i")


def test_ambiguous_order_or_contract():
    db = Mock()
    db.query.return_value = [ORDER, ORDER]
    row, = renewal_report(db, "scope", {"items": [INSTANCE]}, [CONTRACT], date(2026, 12, 18))
    assert row["check"] == "multiple" and "paid_rate" not in row and "reference" not in row
    ambiguous = dict(CONTRACT, rules={"price_terms": [TERM, dict(TERM, payable=0.6)]})
    assert compare(ORDER, INSTANCE, [ambiguous])["check"] == "scope"


def test_itemized_orders_do_not_net_refunds_or_cross_instances():
    from cloudlens.core.services.renewals import collect_parts, reconcile_parts

    day = ORDER["day"]
    base = dict(InstanceID="i", BillingDate=day, ProductCode="ecs", Item="SubscriptionOrder",
                Currency="CNY", SubscriptionType="Subscription", BillingItem="实例", CommodityCode="vm",
                ServicePeriod="1", ServicePeriodUnit="月", InstanceSpec=INSTANCE["spec"],
                PretaxGrossAmount=1000, PretaxAmount=500)
    fetcher = Mock()
    fetcher.fetch_instance_bill.return_value = [
        base, dict(base, Item="Refund", PretaxAmount=-100), dict(base, InstanceID="other"),
        dict(base, BillingItem="数据盘", PretaxGrossAmount=40, PretaxAmount=30),
        dict(base, BillingItem="操作系统", PretaxGrossAmount=0, PretaxAmount=0),
    ]
    row = dict(instance_id="i", day=day, amount=530, gross=1040)
    data = collect_parts(fetcher, [row, dict(row, instance_id="other")])
    fetcher.fetch_instance_bill.assert_called_once_with(
        day[:7], billing_date=day, granularity="DAILY", strict=True, subscription_items=True, page_size=100)
    disk = dict(TERM, target="数据盘", families=[], duration="不限时长")
    contracts = [dict(CONTRACT, rules=dict(price_terms=[TERM, disk]))]
    result = reconcile_parts(row, data["i"], INSTANCE, contracts)
    assert result["check"] == "review"
    assert [p["check"] for p in result["parts"]] == ["within", "review"]
    assert reconcile_parts(row, data["i"], INSTANCE, [CONTRACT])["check"] == "partial"
    for changed in (dict(row, gross=1041), dict(row, amount=531)):
        mismatch = reconcile_parts(changed, data["i"], INSTANCE, contracts)
        assert mismatch["check"] == "mismatch" and "parts" not in mismatch
    assert reconcile_parts(dict(row, day="2026-12-15"), data["i"], INSTANCE, contracts) == {}


def test_itemized_fetch_failure_is_not_a_clean_bill():
    from cloudlens.core.services.renewals import collect_parts, reconcile_parts

    fetcher = Mock()
    fetcher.fetch_instance_bill.side_effect = RuntimeError("incomplete")
    row = dict(instance_id="i", day=ORDER["day"])
    data = collect_parts(fetcher, [row])
    assert reconcile_parts(row, data["i"], INSTANCE, [CONTRACT])["check"] == "unavailable"
