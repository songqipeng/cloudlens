from datetime import date
from decimal import Decimal as D
from unittest.mock import Mock
import json

import pytest

from cloudlens.core.billing import finance as f
from cloudlens.core.billing.renewal_cause import purchase_period

DAY = date(2026, 12, 16)


def transaction(i, kind, flow, value):
    return dict(
        TransactionType=kind,
        TransactionFlow=flow,
        Amount=value,
        TransactionChannel="AccountBalance",
        FundType="Cash",
        TransactionTime="2026-12-16T21:06:00Z",
        RecordID=str(i),
        TransactionNumber=str(i),
    )


def test_cash_reconciliation_matches_amount_and_id_without_recounting_deposits():
    tx = [
        transaction(1, "Consumption", "Expense", "1,000.45"),
        transaction(2, "Payment", "Income", 8000),
        transaction(3, "Refund", "Income", 50),
        dict(transaction(4, "Consumption", "Expense", 9), FundType="Coupon"),
    ]
    rows = f.cash_rows(tx, DAY, DAY)
    result = f.cash_summary(dict(end=DAY, rows=rows), {f.fingerprint(1): D("1000.45"), f.fingerprint(9): D(22)})
    assert result["net"] == D("950.45") and result["deposit"] == 8000
    assert result["matched"] == 1 and result["matched_amount"] == D("1000.45")
    assert result["rows"][0]["time"] == "2026-12-16T21:06:00"
    assert "record" not in result["rows"][0]
    assert f.cash_summary(dict(end=DAY, rows=rows), {f.fingerprint(1): D(20)})["matched"] == 0
    with pytest.raises(ValueError):
        f.cash_rows(tx + tx, DAY, DAY)
    rows = f.cash_rows([transaction(1, "Unknown", "Expense", 10)], DAY, DAY)
    assert f.cash_summary(dict(end=DAY, rows=rows), {})["net"] is None


def test_partial_pages_never_published():
    client = Mock()
    client.do_action_with_exception.return_value = json.dumps(
        {"Code": "Success", "Data": {"TotalCount": 2, "AccountTransactionsList": {"AccountTransactionsList": [{}]}}}
    )
    with pytest.raises(ValueError, match="Incomplete"):
        f.pages(client, DAY, DAY, True)


def test_refunded_components_and_remaining_service_conserve_charge():
    row = dict(
        item="SubscriptionOrder",
        billing_date=str(DAY),
        instance_id="test",
        product_code="emr",
        pretax_amount=D(130),
        gross=D(155),
        discount=D(25),
    )
    rows = [row, dict(row, item="Refund", pretax_amount=D(-30))]
    line = dict(
        item="SubscriptionOrder",
        day=str(DAY),
        product="emapreduce",
        instance="test",
        amount="30",
        start=str(DAY),
        end="2026-12-17",
    )
    source = dict(rows=[line, dict(line, amount="100", start="2026-12-17", end="2027-01-17")])
    f.attach_gaap(rows, {"a": source, "b": source})
    assert len(rows) == 3 and row["pretax_amount"] == 100
    assert row["service_start"] == date(2026, 12, 17) and rows[2]["service_end"] == date(2026, 12, 17)
    for field, total in [("gross", 155), ("discount", 25), ("pretax_amount", 130)]:
        assert rows[0][field] + rows[2][field] == total


def test_ambiguous_terms_do_not_replace_estimates():
    row = dict(
        item="SubscriptionOrder", billing_date=str(DAY), instance_id="test", product_code="ecs", pretax_amount=D(110)
    )
    line = dict(
        item="SubscriptionOrder",
        day=str(DAY),
        product="ecs",
        instance="test",
        amount="110",
        start=str(DAY),
        end="2026-12-17",
    )
    f.attach_gaap([row], {"a": dict(rows=[line]), "b": dict(rows=[dict(line, end="2027-12-17")])})
    assert "service_start" not in row


def test_net_upgrade_needs_unique_instance_and_period():
    order = dict(PretaxAmount=20, ProductCode="mail", PaymentTime="2026-12-15T16:00:00Z")
    children = [
        dict(
            PretaxAmount=40,
            InstanceIDs=["one"],
            UsageStartTime=order["PaymentTime"],
            UsageEndTime="2027-01-15T16:00:00Z",
        ),
        dict(PretaxAmount=-20, InstanceIDs=["one"]),
    ]
    assert purchase_period(order, children)["end"] == "2027-01-16"
    children[1]["InstanceIDs"] = ["two"]
    assert purchase_period(order, children) is None


@pytest.mark.parametrize(
    "amount,limit,projection,status",
    [
        (80, None, None, "unset"),
        (None, 100, None, "unknown"),
        (60, 100, None, "ok"),
        (80, 100, None, "near"),
        (75, 100, 100, "projected"),
        (100, 100, 120, "over"),
    ],
)
def test_budget_warnings(amount, limit, projection, status):
    assert f.risk(amount, limit, 80, projection) == status


def test_normalized_growth_and_instance_evidence():
    key = ("ecs", "a", "SubscriptionOrder")
    assert f.changes({key: D(3100)}, {key: D(3000)}, 31, 30)["delta"] == 0
    result = f.changes({key: D(3100), ("slb", "b", "PayAsYouGoBill"): D(1200)}, {key: D(3000)}, 31, 30)
    assert result["alert"] and result["details"][0]["reason"] == "new"
    assert result["drivers"][0]["product"] == "slb"


def test_savings_capped_at_contract_and_refunds_excluded(monkeypatch):
    from cloudlens.core.services import renewals

    monkeypatch.setattr(
        renewals,
        "reconcile_parts",
        lambda *args: dict(
            parts=[
                dict(item="cpu", gross=100, amount=40, candidate_rate=0.6, check="within"),
                dict(item="disk", gross=100, amount=90, candidate_rate=0.6, check="review"),
            ]
        ),
    )
    row = dict(
        item="SubscriptionOrder",
        product_code="ecs",
        instance_id="one",
        billing_date=str(DAY),
        pretax_amount=D(130),
        gross=D(200),
    )
    items = {str(DAY): {"one": dict(lines=[dict(spec="one")])}}
    assert f.contract_savings(items, [row], [])["amount"] == 40
    assert f.contract_savings(items, [row, dict(row, item="Refund")], [])["amount"] is None


def test_forecast_uses_only_days_of_service_in_month():
    order = dict(
        subscription_type="Subscription",
        pretax_amount=D(310),
        billing_date=str(DAY),
        service_start=date(2026, 12, 22),
        service_end=date(2027, 1, 22),
    )
    future = dict(order, service_start=date(2027, 1, 1), service_end=date(2027, 2, 1))
    usage = dict(through=str(DAY), estimates=[dict(amount=D(50))])
    result = f.resource_forecast(
        [order, future, dict(order, pretax_amount=D(-50))], {DAY: 1}, DAY.replace(day=1), DAY, D(400), usage
    )
    assert result == 550


def test_large_offsetting_refunds_do_not_dominate_root_cause():
    result = f.changes(
        {
            ("ecs", "x", "SubscriptionOrder"): D(30000),
            ("ecs", "x", "Refund"): D(-29900),
            ("sls", "log", "PayAsYouGoBill"): D(3500),
        },
        {},
        30,
        30,
    )
    assert result["drivers"][0]["product"] == "sls"
    assert result["drivers"][1]["delta"] == 100 and len(result["drivers"][1]["components"]) == 2


def test_refund_closes_superseded_term_without_repricing_prior_days():
    from cloudlens.core.billing.analysis import allocation

    start = date(2026, 9, 26)
    cutoff = date(2026, 10, 22)
    original = date(2026, 12, 26)
    bill = dict(
        item="SubscriptionOrder",
        billing_date="2026-09-24",
        product_code="kvstore",
        instance_id="i",
        pretax_amount=D("1908.36"),
        service_start=start,
        service_end=original,
    )
    refund = dict(bill, item="Refund", billing_date="2026-10-21", pretax_amount=D("-1367.4"))
    term = dict(
        item=bill["item"],
        product="kvstore",
        instance="i",
        day=bill["billing_date"],
        start=str(start),
        end=str(cutoff),
        amount="1908.36",
    )
    credit = dict(term, item="Refund", day=refund["billing_date"], amount="-1367.4")
    f.attach_gaap([bill, refund], {"oct": dict(rows=[term])})
    assert "settled" not in bill
    f.attach_gaap([bill, refund], {"oct": dict(rows=[term, credit])})
    assert bill["settled"] == cutoff

    def cost(a, b):
        return allocation(bill["pretax_amount"], start, 91, a, b, bill["settled"])

    assert cost(cutoff, original) == 0
    assert cost(start, date(2026, 9, 30)) == bill["pretax_amount"] * 5 / 91
    assert cost(start, cutoff) == bill["pretax_amount"]
