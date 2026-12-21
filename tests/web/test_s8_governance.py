import sqlite3
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException

from cloudlens.core.services.slb_review import RULES, assess
from cloudlens.core.services.snapshot_policy import classify
from web.backend.api.v1 import savings_tasks as api


def test_protect_latest_tagged_and_uncertain():
    rows = [
        dict(
            SnapshotId=str(i),
            SourceDiskId="gone",
            CreationTime=f"2026-01-0{i}T12:00:00Z",
            Usage="none",
            Status="accomplished",
        )
        for i in range(1, 5)
    ]
    rows[0]["Tags"] = {"Tag": [{"Key": "keep"}]}
    rows[1]["RetentionEndTime"] = "2026-02-01T00:00:00Z"
    result = classify(rows, {}, 1800000000000, 2, 30)
    assert [r["protected"] for r in result] == [True, True, False, True]
    assert result[2]["expired"] and result[2]["orphan"]
    assert all(r["protected"] for r in classify(rows, None, 1800000000000, 2, 30))


def test_peak_overrides_low_p95():
    windows = {d: {k: dict(status="complete", p95=0, peak=0) for k in RULES["slb"][1]} for d in [7, 30, 90]}
    assert assess(windows)["state"] == "quiet"
    windows[90]["InstanceTrafficTX"]["peak"] = 100
    assert assess(windows)["minimum"][-1] == 200
    windows[90]["InstanceTrafficTX"]["peak"] = 1e6
    assert assess(windows)["state"] == "active"
    del windows[7]
    assert assess(windows)["state"] == "missing"


class DB:
    def __init__(self):
        self.c = sqlite3.connect(":memory:", isolation_level=None)
        self.c.row_factory = sqlite3.Row
        self.c.executescript("""
        CREATE TABLE savings_tasks(scope,id,instance,annual,executed,note);
        CREATE TABLE savings_flow(scope,task_id,revision,step,actor,owner,note,executed,payload);
        CREATE TABLE savings_monthly(scope,period,subject,previous,task_id,baseline,actual,evidence,actor,recorded,UNIQUE(scope,period,subject,previous));
        """)

    def execute(self, sql, args=()):
        sql = sql.replace("%s", "?").replace(" FOR UPDATE", "").replace("NOW()", "CURRENT_TIMESTAMP")
        return self.c.execute(sql, tuple(str(x) if isinstance(x, (Decimal, date)) else x for x in args))

    def query(self, sql, args):
        return [dict(r) for r in self.execute(sql, args)]

    def query_one(self, sql, args):
        return next(iter(self.query(sql, args)), None)

    def begin_transaction(self):
        self.c.execute("BEGIN")

    def rollback(self):
        self.c.rollback()

    def commit(self):
        self.c.commit()


def test_governed_post(monkeypatch):
    db = DB()
    tid = "a" * 32
    db.execute("INSERT INTO savings_tasks(scope,id,instance) VALUES ('a',%s,'instance')", (tid,))
    monkeypatch.setattr(api, "storage", lambda account: (db, account))
    monkeypatch.setattr(api, "today", lambda: date(2026, 12, 21))
    monkeypatch.setattr(api, "ensure_ledger", lambda db: None)

    def send(n, step, actor="owner", account="a", **kw):
        return api.advance(
            tid, api.Action(version=n, step=step, note="ticket", **kw), account, dict(username=actor, role="admin")
        )

    def assign(n):
        send(n, "assign", "manager", owner="owner", annual=120)

    assign(0)
    with pytest.raises(HTTPException):
        send(1, "approve")
    with pytest.raises(HTTPException):
        send(1, "approve", "admin", "b")
    send(1, "reject", "admin")
    with pytest.raises(HTTPException):
        send(2, "execute", executed="2026-10-01")
    assign(2)
    send(3, "approve", "admin")
    send(4, "fail")
    send(5, "rollback")
    assign(6)
    send(7, "approve", "admin")
    send(8, "execute", executed="2026-10-01")
    ev = dict(before=100, after=60, volume=10, new_volume=20, paid=80, new_paid=40, p95=20, new_p95=35, limit=30)
    assert api.Evidence(**ev).result()["net"] == 80
    with pytest.raises(HTTPException):
        send(9, "post", month="2026-11", evidence=ev)
    assert not db.query("SELECT * FROM savings_monthly", ())
    ev["new_p95"] = 20
    send(9, "post", month="2026-11", evidence=ev)
    with pytest.raises(HTTPException):
        send(9, "post", month="2026-11", evidence=ev)
    assert len(db.query("SELECT * FROM savings_monthly", ())) == 1
    assert db.query_one("SELECT * FROM savings_monthly", ())["actual"] == "120.00"
