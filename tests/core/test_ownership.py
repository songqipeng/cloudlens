from datetime import date
from decimal import Decimal
from cloudlens.core.billing.analysis import analyze


def test_split_priority_credits_and_comparison():
    today, prior = date(2026, 12, 3), date(2026, 12, 2)

    def line(day, amount, instance):
        return dict(
            billing_date=str(day),
            pretax_amount=Decimal(amount),
            subscription_type="PayAsYouGo",
            instance_id=instance,
            product_name="ECS",
        )

    rows = [line(today, "101", "i"), line(today, "-1", "i"), line(prior, "80", "i"), line(today, "12", "j")]
    targets = [dict(project="p", department="A", percent=65), dict(project="q", department="A", percent=35)]
    rules = [
        dict(field_name="product_name", source_value="ECS", targets=[dict(project="s", department="B", percent=100)]),
        dict(field_name="instance_id", source_value="i", targets=targets),
    ]

    def report(dim, active):
        return analyze(rows, {today, prior}, today, today, dim, prior, rules=active)

    r = report("project", rules)
    assert r["charged"] == r["accrued"] == 112
    assert r["lines"] == 3
    assert {x["name"]: (x["charged"], x["base_accrued"]) for x in r["rows"]} == {
        "p": (65, 52),
        "q": (35, 28),
        "s": (12, 0),
    }
    assert {x["name"]: x["charged"] for x in report("department", rules)["rows"]} == {"A": 100, "B": 12}
    assert report("project", [])["rows"][0]["name"] == "未分配"
