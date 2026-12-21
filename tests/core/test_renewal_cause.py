from datetime import date
from decimal import Decimal

import pytest

from cloudlens.core.billing.renewal_cause import match, normalize

DAY = date(2026, 12, 16)
PARENT = dict(OrderId="a", PaymentStatus="Paid", OrderType="Renew", SubscriptionType="Subscription",
              ProductCode="ecs", Currency="CNY", PaymentTime="2026-12-15T16:00:03Z", PretaxAmount="21.50")
CHILDREN = [
    dict(PARENT, SubOrderId="s1", InstanceIDs='["i-1"]', PretaxAmount="10.00", UsageStartTime="2026-12-18T16:00:00Z"),
    dict(PARENT, SubOrderId="s2", InstanceIDs=["i-2"], PretaxAmount="11.50"),
]
BILLS = [dict(product="ecs", instance="i-1", amount=10), dict(product="ecs", instance="i-2", amount=Decimal("11.5"))]


def test_multi_instance_paid_parent_is_batch_renewal():
    rows = normalize(PARENT, CHILDREN, DAY)
    result = match(BILLS, rows)
    assert result["label"] == "批量续订" and result["orders"] == 1
    assert result["amount"] == Decimal("21.50")
    assert result["lines"][0]["paid"] == "00:00:03"
    assert result["lines"][0]["start"] == "2026-12-19"
    assert "parent" not in result["lines"][0]
    rows[1]["parent"] = "other"
    assert match(BILLS, rows)["label"] == "多笔续订"


@pytest.mark.parametrize("change", [
    dict(OrderType="New"), dict(OrderType="Upgrade"), dict(PaymentStatus="Unpaid"),
    dict(PaymentTime="2026-12-16T16:00:00Z"), dict(Currency="USD"), dict(PretaxAmount="22.00"),
])
def test_unrelated_unpaid_and_mismatched_orders_are_not_renewals(change):
    assert normalize(dict(PARENT, **change), CHILDREN, DAY) == []


def test_never_claim_ambiguous_bills_or_double_count_suborders():
    rows = normalize(PARENT, CHILDREN, DAY)
    assert match(BILLS, rows + rows) is None
    assert match(BILLS, [dict(rows[0], product="emr")]) is None
    assert match(BILLS, [dict(rows[0], amount="10.01")]) is None
    partial = match(BILLS + [BILLS[0]], rows)
    assert partial["label"] == "续订" and partial["count"] == 1 and partial["bill_count"] == 3


def test_small_renewal_or_recurring_orders_do_not_explain_a_large_spike(monkeypatch):
    from unittest.mock import Mock
    from cloudlens.core.billing import renewal_cause as rc

    db = Mock()
    db.query_one.return_value = {"amount": 0}
    monkeypatch.setattr(rc, "evidence", lambda *a: {"amount": Decimal(600), "summary":"批量续订"})
    assert rc.spike_reason(db, "cf", DAY, None, 1100, 100) == "批量续订"
    assert rc.spike_reason(db, "cf", DAY, None, 2100, 100).startswith("上涨主因待核查")
    db.query_one.return_value = {"amount": 1400}
    assert rc.spike_reason(db, "cf", DAY, None, 1100, 100).startswith("上涨主因待核查")


def test_archived_periods_recheck_bill_identity_and_survive_cache_expiry():
    import json
    from types import SimpleNamespace
    from unittest.mock import Mock
    from cloudlens.core.billing.renewal_cause import attach_periods

    details = normalize(PARENT, CHILDREN, DAY)
    details[0]["end"] = "2027-01-19"
    db = Mock()
    db.query.return_value = [dict(day=DAY, details=json.dumps(details))]
    config = SimpleNamespace(access_key_id="fixture", name="fixture")
    bill = dict(item="SubscriptionOrder", product_code="ecs", instance_id="i-1",
                billing_date=str(DAY), subscription_type="Subscription", pretax_amount=Decimal("10"))
    changed = dict(bill, pretax_amount=Decimal("9"))
    attach_periods([bill, changed], config, db, "scope")
    assert bill["service_start"] == date(2026, 12, 19)
    assert bill["service_end"] == date(2027, 1, 19)
    assert "payment_time" not in changed
