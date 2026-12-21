import json
from datetime import date
from decimal import Decimal
from unittest.mock import Mock
import pytest
from cloudlens.core.billing.expiry import inventory, merge
from cloudlens.core.billing.closing import reconcile
from cloudlens.core.billing.finance import fingerprint
from web.backend.services import operations as ops


def test_cross_year_inventory():
    client = Mock()

    def page(n):
        return json.dumps(
            {
                "Data": {
                    "PageNum": n,
                    "TotalCount": 2,
                    "InstanceList": [{"InstanceID": str(n), "EndTime": "2026-12-31T16:00:00Z", "ProductCode": "rds"}],
                }
            }
        )

    client.do_action_with_exception.side_effect = [page(1), page(2)]
    data = inventory(client, "subscription")
    assert [r["day"] for r in data["rows"]] == ["2027-01-01"] * 2
    data["checked"] = "2026-12-15T10:00:00+08:00"
    db = Mock()
    db.query.return_value = [dict(source="subscription", payload=data)]
    rows, status = merge(
        db, "demo", [dict(day="2026-12-20", instance="1", product="RDS")], date(2026, 12, 15), date(2027, 12, 15)
    )
    assert len(rows) == 2 and not status[0]["stale"]
    client.do_action_with_exception.side_effect = [page(1), page(1)]
    with pytest.raises(ValueError):
        inventory(client, "subscription")


def test_reconciliation():
    day = "2026-01-31"
    order = dict(sub="s", parent="p", amount="10", product="ecs", instance="i")
    bill = dict(item="SubscriptionOrder", billing_date=day, instance_id="i", product_code="ecs", amount=Decimal("10"))
    ledger = dict(end=day, rows=[dict(record=fingerprint("p"), kind="expense", amount="9")])
    checks = reconcile([bill, bill], [(day, order)], ledger, 20, 18, day)
    assert "0/1" in checks[0]["result"] and checks[2]["gap"] == 2
    assert checks[3]["name"] == "订购待核实" and checks[4]["gap"] == 1
    checks = reconcile([bill], [(day, order)], None, 10, None, day)
    assert "1/1" in checks[0]["result"] and "缺失" in checks[1]["result"] and checks[2]["gap"] is None


def test_archive_months_and_gaps(monkeypatch):
    db = Mock()
    db.query_one.return_value = None
    valid = {ops.bounds(f"2026-{i:02d}")[1]: 1 for i in range(1, 13)}
    monkeypatch.setattr(ops, "context", lambda config: (db, "acct", date(2027, 1, 2), valid, {}))
    monkeypatch.setattr(
        ops,
        "statement",
        lambda s, c, m: dict(period=m, official=True, net=0, complete=True, cash_through=str(ops.bounds(m)[1])),
    )
    save = Mock()
    monkeypatch.setattr(ops, "put", save)
    ops.prepare_archives(None)
    assert [(call.args[3], len(call.args[5]["months"])) for call in save.call_args_list] == [
        ("2026-Q4", 3),
        ("2026-Q3", 3),
        ("2026-Q2", 3),
        ("2026-Q1", 3),
        ("2026", 12),
    ]
    del valid[date(2026, 12, 31)]
    save.reset_mock()
    ops.prepare_archives(None)
    assert [c.args[3] for c in save.call_args_list] == ["2026-Q3", "2026-Q2", "2026-Q1"]


def test_cash_timing_and_same_day_overrides(monkeypatch):
    db = Mock()
    db.query.return_value = [dict(instance="a", pay_day=date(2026, 12, 25), amount=100)]
    ledger = {
        "x": dict(payload=dict(product="ecs", instance="a", day="2026-12-25", amount="8.12"), rev=1),
        "y": dict(payload=dict(product="rds", instance="a", day="2026-12-25", amount="0.05"), rev=1),
        "z": dict(payload=dict(product="a", instance="b", day="2026-12-31", amount="7.01"), rev=1),
    }
    monkeypatch.setattr(ops, "records", lambda *a: ledger)
    plans = ops.payment_schedule(db, "demo")
    assert len(plans) == 3
    report = ops.funding_warning(plans, date(2026, 12, 20), "8.17")
    assert report["first"]["day"] == "2026-12-31"
    assert report["shortfall"] == Decimal("7.01")
    assert report["days"][0]["remaining"] == 0


def test_cash_and_cost_distribution(monkeypatch):
    from web.backend.api.v1 import operations as api

    monkeypatch.setattr(api, "args", lambda a: ((None, "fixture"), None))
    put = Mock()
    monkeypatch.setattr(ops, "put", put)
    plan = api.Annual(year=2026, resource=120, cash=120, growth=0, weights=[1] * 12, cash_weights=[0] * 11 + [1], rev=0)
    api.annual("fixture", plan, "tester")
    payload = put.call_args.args[5]
    assert payload["costs"] == [10] * 12
    assert payload["cashflow"] == [0] * 11 + [120]


def test_reprice_conflict_and_future_price():
    from cloudlens.core.billing.closing import reprice

    def contract(year, rate):
        return dict(
            effective_from=f"{year}-01-01",
            effective_to=f"{year}-12-31",
            rules=dict(price_terms=[dict(code="vm", target="实例", duration="不限时长", payable=rate)]),
        )

    active = contract(2026, 0.8)
    quote = contract(2027, 0.6)
    r = dict(day="2026-12-01", product="ecs", code="vm", part="实例", gross=Decimal(100), amount=Decimal(80))
    result = reprice([r, dict(r, code="none")], [active], quote)
    assert result["totals"]["saving"] == 20 and result["matched"] == result["skipped"] == 1
    quote["rules"]["price_terms"] += contract(2027, 0.5)["rules"]["price_terms"]
    assert reprice([r], [active], quote)["totals"]["saving"] is None


def test_shared_accrual_consistency():
    from cloudlens.core.billing.closing import allocate_gaap

    rule = dict(
        field_name="resource_group",
        source_value="shared",
        targets=[dict(department="d1", project="p1", percent=35), dict(department="d2", project="p2", percent=65)],
    )
    bill = dict(product_code="rds", instance_id="r", resource_group="shared")
    line = dict(product="rds", instance="r", cost="100.00")
    result = allocate_gaap([line], [bill], [rule])
    for group in result.values():
        assert [r["amount"] for r in group] == [65, 35]
    result = allocate_gaap([line], [bill, dict(bill, resource_group="other")], [rule])
    assert result["project"] == [{"name": "未分配", "amount": 100}]


def test_annual_history_and_new_orders():
    from cloudlens.core.billing.finance import reporting_months

    months = reporting_months(date(2027, 1, 2), date(2025, 1, 1))
    assert len(months) == 13 and months[0] == date(2026, 1, 1)
    day = "2026-12-31"
    bill = dict(product_code="test", instance_id="i", billing_date=day, item="SubscriptionOrder", amount=3)
    purchase = dict(day=day, product="test", instance="i", amount=3, record="p")
    ledger = dict(end=day, rows=[dict(record="p", amount=3, kind="expense")])
    checks = reconcile([bill], [], ledger, 3, 3, day, [purchase])
    assert len(checks) == 5 and "1/1" in checks[-1]["result"] and checks[2]["gap"] == 0
