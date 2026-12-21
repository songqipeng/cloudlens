from decimal import Decimal
from unittest.mock import Mock
import json

from cloudlens.core.services.redis_bandwidth import daily_lines, hourly, reconcile, scenarios, HOUR


def test_realistic_itemization_and_rounding():
    bill = dict(
        InstanceID="r-a;r-a-bw;r-a",
        BillingDate="2026-12-18",
        ProductCode="kvstore",
        Currency="CNY",
        Item="PayAsYouGoBill",
        SubscriptionType="PayAsYouGo",
        BillingItem="带宽包秒级计费",
        Usage="2496",
        UsageUnit="MB/小时",
        PretaxAmount="25.4592",
    )
    client = Mock()
    client.do_action_with_exception.return_value = json.dumps(
        dict(
            Success=True,
            Data=dict(
                TotalCount=3,
                Items=dict(
                    Item=[bill, dict(bill, InstanceID="r-other"), dict(bill, Item="WipeZero", PretaxAmount="-.006")]
                ),
            ),
        )
    )
    lines = daily_lines(client, "2026-12-18", "r-a")
    assert len(lines) == 1
    totals = {n: Decimal("25.4592") for n in range(30)}
    days = {n: lines for n in totals}
    same = reconcile(days, totals, 104)
    assert same["amount"] == Decimal("763.776") and same["rate"] == Decimal(".0102")
    assert reconcile(days, totals, 100)["rate"] is None
    totals[2] = Decimal("25")
    assert reconcile(days, totals, 104) == dict(matched=29, amount=None, rate=None)


def test_hourly_risk_uses_matching_hours_and_both_directions():
    a = dict.fromkeys(range(720), 20)
    b = dict.fromkeys(range(720), 40)
    a[1] = 200
    b[2] = 203
    b[3] = 160
    report = scenarios(a, b, 96, 200, Decimal(".0102"))
    assert report["direction"] == "out" and report["p95"] == 40
    current = report["options"][0]
    assert current["exceeded"] == 2 and current["high"] == 3
    assert report["options"][-1]["cost"] == 0
    assert report["options"][1]["difference"] == Decimal("183.60")
    assert scenarios(a, b, 96, 200, None)["options"][0]["cost"] is None
    del a[0]
    assert scenarios(a, b, 96, 200, None)["options"] == []


def test_hourly_filters_ids_duplicates_and_edges():
    row = dict(instanceId="r", Maximum=2**20, timestamp=0)
    values = hourly(
        [
            row,
            dict(row, Maximum=0),
            dict(row, instanceId="b", Maximum=9e8),
            dict(row, timestamp=-720 * HOUR),
            dict(row, timestamp=-1),
        ],
        "r",
        0,
    )
    assert values == {0: 1}
