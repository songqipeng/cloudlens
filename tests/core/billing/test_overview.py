from types import SimpleNamespace
from unittest.mock import patch

from cloudlens.core.billing.overview import get_billing_overview_from_db


@patch("cloudlens.core.billing.overview.DatabaseFactory.create_adapter")
def test_net_cost_and_exact_account(factory):
    db = factory.return_value
    db.query.return_value = [
        ("Compute", "ecs", "Postpaid", "10.0051"),
        ("Compute", "ecs", "Prepaid", "-3.0051"),
        ("Disk", "disk", "Prepaid", "-2.00"),
    ]
    account = SimpleNamespace(access_key_id="1234567890abc", name="a_%")
    result = get_billing_overview_from_db(account, "2026-09")
    sql, params = db.query.call_args.args
    assert "account_id = %s" in sql and "LIKE" not in sql
    assert params == ("1234567890-a_%", "2026-09")
    assert result["total_pretax"] == 5
    assert result["by_product"] == {"ecs": 7, "disk": -2}
    db.query.return_value = [{"total_pretax": 0}]
    assert get_billing_overview_from_db(account, "2026-09")["total_pretax"] == 0
    db.query.return_value = []
    assert get_billing_overview_from_db(account, "2026-09") is None


def test_breakdown_cache_separates_accounts_and_months(monkeypatch):
    from web.backend.api.v1 import costs

    cache = {}

    class TestCache:
        def get(self, resource_type, account_name):
            return cache.get((resource_type, account_name))

        def set(self, resource_type, account_name, data):
            cache[resource_type, account_name] = data

    def totals(account, billing_cycle, force_refresh=False):
        amount = {"a": 100, "ab": 200}[account.name] + int(billing_cycle[-2:])
        return {"billing_cycle": billing_cycle, "total_pretax": amount, "by_product": {"ecs": amount}}

    monkeypatch.setattr(costs, "CacheManager", lambda **kw: TestCache())
    monkeypatch.setattr(costs, "get_account", lambda name: SimpleNamespace(name=name))
    monkeypatch.setattr(costs, "_get_billing_overview_totals", totals)
    for name, month, expected in [("a", "01", 101), ("a", "02", 102), ("ab", "01", 201), ("a", "01", 101)]:
        response = costs.get_cost_breakdown(name, False, f"2026-{month}")
        assert response["data"]["total"] == expected
    assert response["cached"]
