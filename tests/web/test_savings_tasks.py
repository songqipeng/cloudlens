from datetime import date, timedelta
from decimal import Decimal

import pytest

from web.backend.api.v1.savings_tasks import compare

DAY = date(2026, 9, 10)


@pytest.mark.parametrize("after", [5, 10, 15])
def test_signed_difference_excludes_execution_day(after):
    task = {"executed": DAY, "instance": "test"}
    rows = [
        {"billing_date": DAY + timedelta(days=i), "amount": Decimal(10 if i < 0 else after)}
        for i in range(-7, 8)
    ]
    assert compare(task, rows, DAY + timedelta(days=7)) == "waiting"
    now = DAY + timedelta(days=8)
    assert compare(task, rows[:-1], now) == "missing"
    assert "difference" not in task
    assert compare(task, rows, now) == "compared"
    assert task["difference"] == 7 * (10 - after)


def test_unmeasurable():
    assert compare({"executed": None}, [], DAY) == "planned"
    assert compare({"executed": DAY, "instance": ""}, [], DAY) == "manual"


def test_monthly_rollover_and_revisions():
    from web.backend.api.v1.savings_tasks import monthly_summary

    goal = dict(subject="goal", goal=Decimal("100"), period="2027-01", actor="user", recorded="2027-01-02")
    result = dict(subject="item", period="2027-01", baseline=Decimal("10.01"))
    months = monthly_summary([
        dict(goal, id=1), dict(result, id=2, actual=Decimal("5.01")),
        dict(result, id=3, actual=Decimal("12.03")), dict(goal, id=4, goal=Decimal("150.50")),
        dict(result, id=5, subject="other", actual=Decimal("9.99")),
    ], date(2027, 1, 2))
    assert [m["month"] for m in months] == ["2026-08","2026-09","2026-10","2026-11","2026-12","2027-01"]
    assert months[0]["net"] is None
    assert months[-1]["net"] == Decimal("-2.00")
    assert months[-1]["target"] == Decimal("150.50")
    assert [r["id"] for r in months[-1]["history"]] == [2, 1]


def test_monthly_task_scope_and_evidence():
    from fastapi import HTTPException
    from web.backend.api.v1.savings_tasks import MonthlyEntry, entry_subject

    payload = dict(month="2026-09", baseline=100, actual=20, evidence="invoice")
    task = dict(executed=DAY, instance="i-one")
    a, b = [MonthlyEntry(task_id=c*32, **payload) for c in "ab"]
    assert entry_subject(a, task, DAY) == entry_subject(b, task, DAY)
    manual = dict(task, instance="")
    assert entry_subject(a, manual, DAY) != entry_subject(b, manual, DAY)
    for invalid in [None, dict(task, executed=None), dict(task, executed=date(2026, 10, 1))]:
        with pytest.raises(HTTPException):
            entry_subject(a, invalid, DAY)
    for change in [dict(evidence="  "), dict(month="2026-10"), dict(goal=20), dict(actual=None)]:
        with pytest.raises(HTTPException):
            entry_subject(MonthlyEntry(task_id="a"*32, **(payload | change)), task, DAY)


def test_stale_goal_rejected(monkeypatch):
    from unittest.mock import Mock
    from fastapi import HTTPException
    from web.backend.api.v1 import savings_tasks as service

    db = Mock()
    db.query_one.return_value = {"id": 9}
    monkeypatch.setattr(service, "today", lambda: DAY)
    monkeypatch.setattr(service, "storage", lambda account: (db, "private-scope"))
    with pytest.raises(HTTPException) as error:
        service.save_monthly(service.MonthlyEntry(month="2026-09", previous=8, goal=100), "acct", "tester")
    assert error.value.status_code == 409
    assert db.query_one.call_args.args[1] == ("private-scope", "2026-09", "goal")
    assert db.execute.call_count == 1


def test_monthly_api_with_isolated_ledger(monkeypatch):
    import sqlite3
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from web.backend.api.v1 import savings_tasks as service

    class IsolatedLedger:
        def __init__(self):
            self.conn = sqlite3.connect(":memory:", check_same_thread=False)
            self.conn.row_factory = sqlite3.Row

        def execute(self, sql, args=()):
            if "CREATE TABLE IF NOT EXISTS savings_monthly" in sql:
                sql = sql.split(") CHARACTER SET")[0] + ")"
                sql = sql.replace("BIGINT AUTO_INCREMENT PRIMARY KEY", "INTEGER PRIMARY KEY")
                sql = sql.replace("UNIQUE KEY one_revision", "UNIQUE")
            return self.conn.execute(sql.replace("%s", "?"), tuple(str(x) if isinstance(x, (Decimal, date)) else x for x in args))

        def query(self, sql, args):
            return [dict(r) for r in self.execute(sql, args).fetchall()]

        def query_one(self, sql, args):
            return next(iter(self.query(sql, args)), None)

    db = IsolatedLedger()
    db.execute("CREATE TABLE savings_tasks (id TEXT, scope TEXT, executed TEXT, instance TEXT)")
    for i in "ab":
        db.execute("INSERT INTO savings_tasks VALUES(?,?,?,?)", (i*32,"demo","2026-09-05","i-demo"))
    monkeypatch.setattr(service, "storage", lambda account: (db, account))
    monkeypatch.setattr(service, "today", lambda: DAY)
    app = FastAPI()
    app.include_router(service.router)
    app.dependency_overrides[service.get_current_username] = lambda: "tester"
    url = "/api/optimization/tasks/monthly?account="
    with TestClient(app) as client:
        goal = dict(month="2026-09", goal="100.00")
        assert client.post(url+"demo", json=goal).status_code == 200
        assert client.post(url+"demo", json=goal).status_code == 409
        data = dict(month="2026-09", task_id="a"*32, baseline="100.15", actual="50.10", evidence="proof")
        assert client.post(url+"other", json=data).status_code == 422
        assert client.post(url+"demo", json=data).status_code == 200
        data.update(task_id="b"*32, actual="101.15")
        assert client.post(url+"demo", json=data).status_code == 409
        data["previous"] = 2
        assert client.post(url+"demo", json=data).status_code == 200
        report = service.monthly_data(db, "demo", DAY)[-1]
        assert report["net"] == -1
        assert len(report["entries"]) == len(report["history"]) == 1
        assert report["entries"][0]["actor"] == "tester"
        assert service.monthly_data(db, "other", DAY)[-1]["net"] is None
    db.conn.close()
