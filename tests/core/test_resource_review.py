from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import Mock
from cloudlens.core.services.resource_review import observation, classify, RULES, sample
from web.backend.services.resource_review import resources, accrued_difference

DAY = timedelta(days=1)
END = date(2026, 12, 18)


def test_duplicate_missing_and_impossible_peaks_never_create_idle():
    points = [dict(timestamp=-i * 3600000, Average=0, Maximum=0) for i in range(168)]
    good = observation(points, 0)
    assert classify("oss", {"TotalRequestCount": good}) == "quiet"
    assert observation(points[:-1] + points[:1], 0)["hours"] == 167
    assert observation(points + [dict(timestamp=0, Value=9)], 0)["hours"] == 0
    assert observation([dict(timestamp=0, Average=5, Maximum=0)], 0)["hours"] == 0
    assert classify("eip", {"net_rx.rate": good}) == "missing"


def test_batch_filters_other_instances():
    from datetime import datetime, timezone

    cms = Mock()
    cms.get_metric_statistics.return_value = [dict(BucketName="a", timestamp=0, Value=10)]
    values = sample(cms, "oss", ["a", "b"], datetime.fromtimestamp(0, timezone.utc))
    assert values["a"]["TotalRequestCount"]["peak"] == 10
    assert values["b"]["TotalRequestCount"]["hours"] == 0


def test_throughput_blocks_redis_downsize():
    values = {name: dict(hours=168, avg=0, peak=0) for name in RULES["kvstore"][1]}
    assert classify("kvstore", values) == "low"
    values["UsedQPS"]["peak"] = 44000
    assert classify("kvstore", values) == "throughput"
    values["UsedQPS"]["hours"] = 167
    assert classify("kvstore", values) == "missing"


def bill(p, iid, day, amount):
    return dict(
        product_code=p,
        instance_id=iid,
        billing_date=str(day),
        pretax_amount=Decimal(amount),
        subscription_type="PayAsYouGo",
        asset=(p, iid),
    )


def test_composite_billing_ids_and_cdt_join():
    rows = [
        bill("cdt", "eip-a;traffic", END, 7),
        bill("eip", "eip-a", END, 3),
        bill("cdt", "other;traffic", END, 20),
        bill("kvstore", "r-demo;node;extra", END, 5),
    ]
    assets = resources(rows, {END: 35}, END)
    assert {r["instance"]: r["cost"] for r in assets} == {"eip-a": 10, "r-demo": 5}


def test_after_action_ignores_transition_and_rejects_gaps():
    rows = [bill("slb", "lb-1", END + i * DAY, 10 if i < 0 else 90 if not i else 7) for i in range(-7, 8)]
    valid = {END + i * DAY: 1 for i in range(-7, 8)}
    args = valid, END, END, END + 7 * DAY
    assert accrued_difference(rows, *args)["net"] == 21
    assert accrued_difference(rows[1:], *args)["reason"] == "coverage"
    rows[0]["pretax_amount"] = Decimal(-5)
    assert accrued_difference(rows, *args)["reason"] == "adjustment"
    valid.pop(END)
    assert accrued_difference(rows, *args)["reason"] == "unverified"
