from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import Mock

import pytest

from cloudlens.core.services.savings_verification import verify, bill_evidence

DAY = date(2026, 11, 20)
END = DAY + timedelta(days=9)
DATES = {DAY + timedelta(days=n) for n in range(-45, 11)}


def line(i, **kw):
    return dict(day=DAY + timedelta(days=i), region="cn-test", billing_item="", currency="CNY",
                mode="PayAsYouGo", item="PayAsYouGoBill", unit="秒", period="86400",
                amount=Decimal("18.50") if i < 0 else Decimal("9.25"),
                cfg="", spec="ecs.g7.xlarge" if i < 0 else "ecs.g7.large") | kw


def daily():
    return [line(i) for i in range(-7, 10) if i]


def order(i, **kw):
    return line(i, mode="Subscription", item="SubscriptionOrder", unit="月", period="1") | kw


def test_daily_full_days_use_same_duration_not_annualization():
    result = verify(daily() + [line(0, amount=100)], DAY, DAY, END, DATES)
    assert result["records"] == 9
    assert result["old_spec"] != result["new_spec"]
    assert result["baseline"] == Decimal("166.50")
    assert result["actual"] == result["net"] == Decimal("83.25")


@pytest.mark.parametrize("changes,reason", [
    ({"period":"43200"}, "hours"), ({"currency":"USD"}, "adjustment"),
    ({"amount":None}, "adjustment"), ({"billing_item":"系统盘"}, "adjustment"),
    ({"region":"other"}, "region"), ({"spec":"ecs.g8i.large"}, "shape"),
    ({"cfg":"实例规格族:ecs.g8i"}, "shape"), ({"cfg":"实例规格:ecs.g7.xlarge"}, "shape"),
])
def test_reject_unsafe_daily_comparison(changes, reason):
    rows = daily()
    rows[-1].update(changes)
    result = verify(rows, DAY, DAY, END, DATES)
    assert result["reason"] == reason and "net" not in result


def test_incomplete_or_duplicate_days():
    assert verify(daily()[:-1], DAY, DAY, END, DATES)["reason"] == "coverage"
    assert verify(daily()+[line(1)], DAY, DAY, END, DATES)["reason"] == "coverage"
    assert verify(daily(), DAY, DAY, END, DATES-{DAY-timedelta(days=2)})["reason"] == "unverified"


def test_subscription_only_same_term_net_increases_and_refunds():
    rows = [order(-30), order(0, amount=Decimal("28.50"))]
    result = verify(rows, DAY, DAY, END, DATES)
    assert result["net"] == Decimal("-10.00") and result["mode"] == "subscription"
    assert verify(rows + [order(0,item="Refund")], DAY, DAY, END, DATES)["reason"] == "adjustment"
    assert verify(rows, DAY, DAY, END, DATES-{END})["reason"] == "unverified"
    assert verify([order(-30), order(0, unit="天")], DAY, DAY, END, DATES)["reason"] == "term"
    assert verify([order(-30), order(0, amount=-5)], DAY, DAY, END, DATES)["reason"] == "adjustment"


def test_month_boundary_and_overlapping_action():
    task = dict(id="task", instance="instance", executed=DAY)
    db = Mock()
    assert bill_evidence(db, "scope", task, "2026-11", END)["reason"] == "overlap"
    assert db.query_one.call_args.args[1] == ("scope","instance","2026-10-06","2026-11-28","task")
    db.query_one.return_value = None
    db.query.side_effect = [daily()+[line(10)], [dict(day=d) for d in DATES]]
    result = bill_evidence(db, "scope", task, "2026-11", date(2026, 12, 5))
    assert result["end"] == date(2026, 11, 30) and result["records"] == 10


def test_intervening_shape_change_and_sync_gap():
    rows = [order(-30), order(2, spec="ecs.c7.large"), order(9)]
    assert verify(rows, DAY, END, END, DATES)["reason"] == "intermediate"
    assert verify([rows[0],rows[-1]], DAY, END, END, DATES-{DAY})["reason"] == "unverified"


def test_scoped_api_rejects_missing_task_and_returns_evidence(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from web.backend.api.v1 import savings_tasks as api

    db = Mock()
    db.query_one.side_effect = [None, dict(id="t1", instance="ecs", executed=DAY), None]
    db.query.side_effect = [[order(-30), order(0)], [dict(day=d) for d in DATES]]
    monkeypatch.setattr(api, "today", lambda: END)
    monkeypatch.setattr(api, "storage", lambda a: (db, a))
    app = FastAPI()
    app.include_router(api.router)
    url = "/api/optimization/tasks/t1/verification?month=2026-11&account="
    with TestClient(app) as client:
        assert client.get(url+"other").status_code == 404
        assert db.query_one.call_args.args[1] == ("other", "t1")
        response = client.get(url+"demo")
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["net"] == 9.25 and data["mode"] == "subscription"
        assert all(call.args[1][0] == "demo" for call in db.query.call_args_list)
        assert all("INSERT" not in call.args[0] for call in db.execute.call_args_list)
