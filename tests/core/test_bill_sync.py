from datetime import date, timedelta
from unittest.mock import Mock, patch

import pytest

from cloudlens.core.bill_sync import pending_days, spikes, sync_day
from cloudlens.core.bill_storage import BillStorageManager


TODAY = date(2026, 12, 17)


def test_rechecks_recent_days_and_retries_gap_only():
    start = TODAY - timedelta(days=10)
    verified = {start + timedelta(days=i) for i in range(10) if i != 2}
    assert pending_days(start, TODAY, verified) == [TODAY - timedelta(days=i) for i in [1, 2, 3, 8]]


def test_spike_requires_complete_window_and_both_thresholds():
    daily = {TODAY - timedelta(days=i): 100 for i in range(1, 9)}
    daily[TODAY] = 10000
    day = TODAY - timedelta(days=1)
    daily[day] = 190
    assert not list(spikes(daily, TODAY))
    daily[day] = 200
    assert list(spikes(daily, TODAY)) == [(day, 200, 100, 100)]
    del daily[TODAY - timedelta(days=3)]
    assert not list(spikes(daily, TODAY))


@patch("cloudlens.core.bill_sync.time.sleep")
def test_failed_page_never_written_and_retry_recovers(sleep):
    fetcher = Mock()
    fetcher.fetch_instance_bill.side_effect = [ValueError, ValueError, [{"BillingDate": str(TODAY)}]]
    assert sync_day(fetcher, "test", TODAY)
    assert sleep.call_count == 2
    fetcher._storage.insert_bill_items.assert_called_once()
    fetcher.fetch_instance_bill.side_effect = RuntimeError
    assert not sync_day(fetcher, "test", TODAY)
    fetcher._storage.insert_bill_items.assert_called_once()


@pytest.mark.parametrize("n,amount", [(2, 10), (1, 9)])
def test_reconciliation_rolls_back_before_commit(n, amount):
    storage = BillStorageManager()
    storage._db = Mock()
    storage.db.query_one.return_value = {"n": n, "amount": amount}
    with pytest.raises(ValueError):
        storage.insert_bill_items(
            "a", "2026-12", [{"BillingDate": str(TODAY), "PretaxAmount": 10}], verify_day=str(TODAY)
        )
    storage.db.rollback.assert_called_once()
    storage.db.commit.assert_not_called()


@pytest.mark.parametrize("verified,forecast", [(7, 310.0), (6, None)])
def test_budget_uses_closed_verified_days_only(verified, forecast):
    from datetime import datetime
    from cloudlens.core.budget_manager import Budget, BudgetStorage, AlertThreshold

    bills = Mock()
    bills.db.query_one.side_effect = [{"n": 7}, {"enabled": 1}, {"n": verified}]
    bills.db.query.return_value = [{"product_name": "ECS", "amount": 70}]
    budget = Budget(
        id="test",
        name="test",
        period="monthly",
        type="total",
        amount=100,
        start_date=datetime(2026, 1, 1),
        end_date=datetime(2026, 2, 1),
        alerts=[AlertThreshold(50)],
    )
    with patch("cloudlens.core.budget_manager.datetime") as clock:
        clock.now.return_value = datetime(2026, 1, 8, 17)
        status = BudgetStorage.calculate_budget_status(Mock(), budget, "test", bills)
    assert status.predicted_spend == forecast
    assert status.products == ["ECS"]
    assert status.alerts_triggered[0]["threshold"] == 50
    assert bills.db.query.call_args.args[1][-1] == "2026-01-08"
