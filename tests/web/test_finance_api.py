from datetime import date
from unittest.mock import Mock
import pytest
from fastapi import HTTPException
from web.backend.api.v1 import costs
from web.backend.services import finance_report


def test_plan_write_scope_and_validation(monkeypatch):
    db = Mock()
    today = date(2026, 12, 19)
    expires = date(2027, 1, 1)
    monkeypatch.setattr(costs, "get_account", lambda a: a)
    monkeypatch.setattr(costs.verified_costs, "snapshot", lambda *args: (db, "scope-a", today, {}, {}))
    monkeypatch.setattr(finance_report, "calendar", lambda *args: dict(entries=[dict(instance="i", expires=expires)]))
    plan = costs.PaymentPlan(day=today, expires=expires, instance="i", amount=200)
    costs.save_plan("a", plan, "actor")
    assert db.execute.call_args.args[1][:5] == ("scope-a", "i", expires, today, 200)
    plan.instance = "other"
    with pytest.raises(HTTPException):
        costs.save_plan("a", plan, "actor")
    plan.instance = "i"
    plan.amount = None
    costs.save_plan("a", plan, "actor")
    assert db.execute.call_args.args[1] == ("scope-a", "i", expires)
    limits = costs.FinanceLimits(month="2026-12", cash=100, resource=500, threshold=80)
    costs.finance_limits("a", limits, "actor")
    assert db.execute.call_args.args[1][:6] == ("scope-a", "2026-12", 500, 100, 80, "actor")
    limits.month = "2026-11"
    with pytest.raises(HTTPException):
        costs.finance_limits("a", limits, "actor")
