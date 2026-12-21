from datetime import date
from decimal import Decimal as D
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from web.backend.api.v1 import operations as api
from web.backend.services import business as b

BIND = dict(system="订单", org="集团 / 产品", owner="张三", env="生产")
KEY = b.identity("ecs", "i1", "未分配", "未分配")
LINE = dict(product_code="ecs", instance_id="i1", amount=D(100))


def test_binding_and_unassigned():
    cfg = b.update({}, b.Edit(kind="bindings", key=KEY, rev=0, binding=BIND))
    out = b.allocate([LINE, dict(LINE, instance_id="i2")], [], cfg["bindings"], 200)
    assert out["unassigned"] == 100
    assert out["assets"][0]["binding"] == dict(BIND, org="集团/产品")
    assert b.update(cfg, b.Edit(kind="bindings", key=KEY, rev=1, remove=True))["bindings"] == {}
    assert KEY in cfg["bindings"]
    with pytest.raises(HTTPException):
        b.update({}, b.Edit(kind="bindings", key=KEY, rev=0, binding=dict(BIND, org="集团//产品")))


def test_previous_hint_is_not_an_assignment(monkeypatch):
    db = Mock()
    monkeypatch.setattr(api, "args", lambda account: ((db, "scope", date(2026, 2, 1)), None))
    out = b.allocate([LINE], [], {}, 100)
    monkeypatch.setattr(api, "business_statement", lambda *args: dict(locked=False, business=out))
    db.query_one.return_value = dict(payload=dict(bindings={KEY: BIND}))
    r = api.business_report("acct", "2026-01")["business"]
    assert db.query_one.call_args.args[1] == ("scope", "2025-12")
    assert r["assets"][0]["previous"] == BIND and r["unassigned"] == 100


def test_shared_refunds_and_precision():
    rules = [
        dict(
            field_name="instance_id",
            source_value="i1",
            targets=[
                dict(department="研发", project="A", percent="75"),
                dict(department="平台", project="B", percent="25"),
            ],
        )
    ]
    rows = b.allocate([LINE, dict(LINE, amount=D("-10"))], rules, {}, D(90))
    assert [r["cost"] for r in rows["assets"]] == [D("67.50"), D("22.50")]
    assert rows["before"] == rows["after"] == rows["unassigned"] == 90
    assert b.allocate([dict(LINE, amount=D("100.00000000000000000000001"))], rules, {}, D(100))["after"] == 100
    with pytest.raises(HTTPException):
        b.allocate([LINE], rules, {}, D("100.01"))
    rules[0]["targets"][0]["percent"] = "76"
    with pytest.raises(HTTPException):
        b.allocate([LINE], rules, {}, D(100))


def test_close_reads_original_snapshot_and_blocks_changes(monkeypatch):
    db = Mock()
    snap = (db, "scope", date(2026, 12, 1), {}, {})
    db.query_one.return_value = {
        "payload": '{"business":{"before":"92","rev":1}}',
        "actor": "auditor",
        "recorded": "2026-11-30",
    }
    monkeypatch.setattr(api, "args", lambda _: (snap, None))
    result = api.business_report("acct", "2026-10")
    assert result["locked"] and result["business"]["before"] == "92"
    with pytest.raises(HTTPException) as err:
        api.save_business("acct", "2026-10", b.Edit(rev=1, kind="bindings", key=KEY, binding=BIND), "demo")
    assert err.value.status_code == 409
    db.begin_transaction.assert_not_called()


def test_save_version_and_scope(monkeypatch):
    db = Mock()
    snap = (db, "scope", date(2026, 12, 1))
    monkeypatch.setattr(api, "args", lambda _: (snap, None))
    monkeypatch.setattr(
        api,
        "business_statement",
        lambda *a: dict(locked=False, business=dict(assets=[dict(key=KEY)], systems=[], departments=[])),
    )
    db.query_one.side_effect = [None, None, {"n": None}]
    edit = b.Edit(rev=0, kind="bindings", key=KEY, binding=BIND)
    api.save_business("acct", "2026-10", edit, "demo")
    assert db.execute.call_args.args[1][:4] == ("scope", "business", "2026-10", 1)
    db.commit.assert_called_once()
    db.query_one.side_effect = [None, dict(rev=1, payload={})]
    with pytest.raises(HTTPException) as err:
        api.save_business("acct", "2026-10", edit, "demo")
    assert err.value.status_code == 409
    db.rollback.assert_called_once()


def test_metrics_are_independent():
    numbers = dict(api=100000, orders=2000, users=20, gb="0.5", customers=4, output=500, source="运营报表")
    cfg = b.update({}, b.Edit(kind="metrics", key="订单", rev=0, metrics=numbers))
    metrics = cfg["metrics"]["订单"]
    assert b.units(D(100), metrics) == dict(api=10, orders=50, users=5, gb=200, customers=25)
    assert b.units(D(100), dict(api=0, orders=None, gb="0")) == dict.fromkeys(b.UNITS)
    assert b.units(D(0), metrics)["users"] == 0
    with pytest.raises(ValueError):
        b.Metrics(api=-1, source="报表")
    with pytest.raises(ValueError):
        b.Metrics(api=1, source=" ")


def test_hierarchy_performance_and_revisions():
    db = Mock()
    db.query.return_value = [
        dict(id=i, subject="s", instance="i1", baseline=100, actual=actual) for i, actual in [(1, 50), (2, 80)]
    ]
    cfg = dict(
        bindings={KEY: dict(BIND, org="集团/研发")},
        budgets={"集团": "80"},
        metrics={"订单": dict(api=103, output="400", source="运营报表")},
    )
    report = b.report(db, "scope", "2026-11", dict(rev=1, payload=cfg), [LINE], [], 100)
    assert report["ledger_ids"] == [2]
    assert report["departments"][0]["execution"] == 125
    assert [r["saving"] for r in report["departments"]] == [20, 20]
    assert report["systems"][0]["multiple"] == 4
    previous = dict(systems=[dict(name="订单", cost="80", metrics=dict(api=100), resources=[["ecs", "i2"]], count=1)])
    change = b.compare(report, previous)[0]
    assert change["growth"] == 25 and change["volumes"]["api"] == 3
    assert change["added"] == change["removed"] == 1
    assert change["status"] == "成本增长偏快"


def test_shared_savings_only_once():
    group = dict(
        assets=[
            dict(instance="s", product="slb", cost=D(cost), binding=dict(org=org, system="订单"))
            for org, cost in [("A", 25), ("B", 75)]
        ]
    )
    result = b.totals(group, {}, [dict(instance="s", baseline=40, actual=20)])
    assert result["systems"][0]["count"] == 1
    assert [o["saving"] for o in result["departments"]] == [5, 15]
    group["assets"][0]["product"] = "other"
    assert b.totals(group, {}, [dict(instance="s", baseline=40, actual=20)])["unknown_saving"] == 20
