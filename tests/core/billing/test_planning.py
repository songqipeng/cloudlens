from datetime import date
from decimal import Decimal as D
from unittest.mock import Mock

from cloudlens.core.billing import planning


def test_priority_no_duplicate_savings():
    tasks = [
        dict(id=str(i), title="t", annual=100 * i, executed=None, instance=x)
        for i, x in enumerate(["a", "a", "b", "c", "d", "e"])
    ]
    tasks[2]["executed"] = date(2026, 11, 1)
    rows = planning.prioritize(tasks, {"5": D(0)})
    assert [x["state"] for x in rows] == ["verify", "candidate", "candidate", "overlap", "overlap", "verified"]
    assert rows[1]["id"] == "4" and rows[-1]["net"] == 0


def test_cause_includes_credits():
    rows = [
        dict(instance="r", product="p", item=kind, period=period, amount=D(amount))
        for kind, period, amount in [
            ("Refund", 1, -5),
            ("SubscriptionOrder", 1, 500),
            ("PayAsYouGoBill", 0, 100),
            ("PayAsYouGoBill", 1, 90),
        ]
    ]
    result = planning.explain_change(rows)
    assert [(r["reason"], r["delta"]) for r in result] == [("order", 500), ("usage", -10), ("refund", -5)]


def test_collect_all_parts(monkeypatch):
    from cloudlens.core import bill_fetcher
    from cloudlens.core.billing import finance

    config = Mock()
    db = Mock()
    reader = Mock()
    reader.fetch_instance_bill.return_value = [
        dict(
            Currency="CNY",
            Item="PayAsYouGoBill",
            BillingItem="flow",
            ProductCode="network",
            PretaxAmount="5",
            PretaxGrossAmount="10",
        )
    ]
    monkeypatch.setattr(bill_fetcher, "BillFetcher", lambda *args: reader)
    monkeypatch.setattr(finance, "read", lambda *args: {})
    planning.sync_details(db, "demo", config, ["2026-12-01"])
    assert reader.fetch_instance_bill.call_args.kwargs["all_items"]
    assert reader.fetch_instance_bill.call_args.kwargs["strict"]
    assert "flow" in db.execute.call_args.args[1][3]
