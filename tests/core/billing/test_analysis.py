from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import Mock

import pytest

from cloudlens.core.billing.analysis import DIMENSIONS, allocation, analyze, comparison, reconcile, service_days

DAY = timedelta(days=1)
START = date(2024, 2, 1)


@pytest.mark.parametrize(
    "period,unit,expected",
    [
        (1, "月", 29),
        (1, "year", 366),
        (60, "天", 60),
        ("1", "weeks", 7),
        (None, "天", None),
        (0, "日", None),
        (2, "?", None),
    ],
)
def test_service_days(period, unit, expected):
    assert service_days(START, period, unit) == expected


def test_month_end_and_conservation():
    assert service_days(START - DAY, "1", "月") == 29
    amount = Decimal("1299.123456789012")
    parts = [allocation(amount, START, 31, START + i * DAY, START + i * DAY) for i in range(31)]
    assert abs(sum(parts) - amount) < Decimal("1e-20")


@pytest.mark.parametrize("dim", DIMENSIONS)
def test_reconcile_across_dimensions(dim):
    def row(day, cost, period):
        return dict(
            billing_date=str(day),
            subscription_type="Subscription",
            product_name="ECS",
            service_period=period,
            service_period_unit="天",
            pretax_amount=Decimal(cost),
        )

    valid = {START + DAY * i: 0 for i in range(-2, 2)}
    rows = [row(START - DAY, 90, 3), row(START, 30, 3), row(START, -2, 3), row(START + DAY, 5, None)]
    result = analyze(rows, valid, START, START + DAY, dim, START - 2 * DAY, "ecs")
    assert result["charged"] == 33
    assert result["accrued"] == 83
    assert result["carried"] == 60
    assert result["unknown"] == 1
    assert result["base"] == 90 and result["base_accrued"] == 30
    assert not result["gaps"] and not result["previous_gaps"]


def test_missing_day_suppresses_totals_and_forecast():
    result = comparison({START: Decimal(50)}, START + 2 * DAY)
    assert result["current_month"] is result["forecast"] is result["mom"] is None
    assert comparison({}, START)["current_month"] is None


def test_reconciliation_rejects_count_mismatch():
    db = Mock()
    db.query.side_effect = [
        [dict(stamp=str(START), n=2, priced=2, amount=20, cny=2)],
        [dict(day=START, records=3, verified=True, checked=START)],
    ]
    valid, quality = reconcile(db, "a", START + DAY)
    assert valid == {} and quality["mismatches"] == [START]


@pytest.mark.parametrize("dimension", ["day", "month", "product_name", "project"])
def test_advance_renewal_keeps_payment_and_discount_in_separate_windows(dimension):
    row = dict(billing_date=str(START), subscription_type="Subscription",
               service_start=START+2*DAY, service_end=START+6*DAY,
               pretax_amount=Decimal(100), discount=Decimal(20))
    valid = {START+i*DAY: 0 for i in range(-2, 6)}
    booked = analyze([row], valid, START, START+DAY, dimension, START-2*DAY)
    assert booked["charged"] == 100 and booked["accrued"] == booked["accrued_discount"] == 0
    service = analyze([row], valid, START+2*DAY, START+3*DAY, dimension, START)
    assert service["base"] == 100 and service["base_accrued"] == 0
    assert service["accrued"] == service["carried"] == 50
    assert service["charged"] == 0 and service["accrued_discount"] == 10
    assert service["confirmed"] == 1 and service["estimated"] == 0
