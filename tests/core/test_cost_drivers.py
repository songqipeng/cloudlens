from datetime import date
from decimal import Decimal
from unittest.mock import Mock

from cloudlens.core.billing.drivers import breakdown, load_breakdown

DAY = date(2026, 12, 16)


def line(day, amount, **kwargs):
    return dict(product_name="ECS", region="hk", instance_id="i-1", subscription_type="PayAsYouGo",
                item="PayAsYouGoBill", billing_item="计算", unit="小时", code="ecs", spec="ecs.g7.large",
                qty=Decimal(10), amount=Decimal(str(amount)), stamp=f"2026-12-{day:02d}") | kwargs


def test_net_matches_all_components_including_prior_refunds_and_order_timing():
    lines = [line(12,-70,item="Refund"),line(16,300,item="SubscriptionOrder",period="1",period_unit="月"),
             line(16,-15,item="Adjustment"),line(10,105)]
    result = breakdown(lines, DAY)
    changes = {r["kind"]:r for r in result["changes"]}
    assert changes["refund"]["delta"] == 10
    assert changes["usage"]["cause"] == "absent"
    assert changes["order"]["terms"] == ["1月"]
    for key in ("causes","changes"):
        assert sum(r["delta"] for r in result[key]) == 280
    assert len(result["drivers"]) == 2


def test_price_quantity_bridge_preserves_signed_offsets():
    lines = [line(d,20) for d in range(9,16)] + [line(16,30,qty=Decimal(20))]
    change, = breakdown(lines, DAY)["changes"]
    assert change["volume_delta"] == 20
    assert change["rate_delta"] == -10
    assert change["delta"] == 10 and change["cause"] == "volume"
    for field,value in (("unit","天"),("spec","ecs.g7.xlarge"),("billing_item",""),("qty",0)):
        rows = lines[:-1]+[dict(lines[-1],**{field:value})]
        assert breakdown(rows,DAY)["changes"][0]["cause"] == "usage_unknown"


def test_all_rows_are_counted_not_only_top_ten():
    db=Mock()
    db.query.return_value = [line(16,i,instance_id=str(i)) for i in range(1,16)]
    report=load_breakdown(db,"account-A",date(2026,12,9),DAY)
    assert db.query.call_args.args[1]==("account-A","2026-12-09","2026-12-16")
    assert len(report["changes"])==15 and len(report["drivers"])==10
    assert report["drivers"][0]["cause"]=="first_seen"
    assert report["causes"][0]["delta"]==120


def test_microcharges_are_summed_before_display_rounding():
    result = breakdown([line(16,"0.004",instance_id=str(i)) for i in range(3)],DAY)
    assert sum(r["delta"] for r in result["changes"]) == Decimal("0.012")
    assert result["causes"][0]["delta"] == Decimal("0.012")
    assert not result["drivers"]
