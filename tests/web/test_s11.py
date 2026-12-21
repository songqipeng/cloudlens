from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from cloudlens.core import enterprise_jobs as jobs
from web.backend import enterprise as api


@pytest.mark.parametrize("channel", ["wecom", "feishu", "dingtalk"])
def test_probe_retry_once(monkeypatch, channel):
    db = Mock()
    db.query_one.side_effect = [dict(sent=False, attempts=0), dict(sent=False, attempts=1), dict(sent=True, attempts=2)]
    rejected = Mock(status_code=200)
    rejected.json.return_value = {"errcode": 42}
    success = Mock(status_code=200)
    success.json.return_value = {"code": 0}
    call = Mock(side_effect=[rejected, success])
    monkeypatch.setattr(jobs.requests, "post", call)

    def probe():
        return jobs.test_delivery(db, "org", "owner", channel, "a" * 32, "https://example.invalid/test")

    assert not probe()["sent"]
    assert probe()["sent"]
    assert probe()["skipped"] and call.call_count == 2


def test_probe_disabled(monkeypatch):
    monkeypatch.setattr(api, "access", lambda *a: (Mock(), {}))
    monkeypatch.setattr(api, "settings", lambda _: dict(enabled=True, channels=dict(wecom="private")))
    with pytest.raises(HTTPException) as e:
        api.probe("org", api.Probe(channel="wecom", request_id="b" * 32), dict(username="u"))
    assert e.value.status_code == 409


def test_alert_once_and_escalate():
    from datetime import datetime

    from cloudlens.core.enterprise_ops import escalate_notices, publish

    now = datetime(2026, 12, 1)
    db = Mock()
    db.execute.side_effect = [Mock(rowcount=1), None, Mock(rowcount=0)]
    for _ in range(2):
        publish(db, "A", "balance", "day", "low", now)
    assert db.execute.call_count == 3
    db.query.return_value = [dict(org="A", topic="balance", period="day", detail="low")]
    db.execute.side_effect = [Mock(rowcount=1), None, Mock(rowcount=0)]
    escalate_notices(db, now)
    escalate_notices(db, now)
    assert db.execute.call_count == 6


def test_topics(monkeypatch):
    import datetime

    from cloudlens.core.enterprise_ops import report_items
    from web.backend.services import operations as ops

    day = datetime.date(2026, 12, 2)
    db = Mock()
    db.query.side_effect = [[], [dict(date="2026-12-01", increase_amount=99)]]
    monkeypatch.setattr(
        ops, "statement", lambda *a: dict(cost=110, complete=True, official=True, net=5, resource_limit=100)
    )
    monkeypatch.setattr(
        ops, "summary", lambda *a: dict(expiry=[dict(day="2026-12-09")], contracts=[dict(end="2026-12-15")])
    )
    monkeypatch.setattr(ops, "balance", lambda c: dict(cash=9))
    topics = {"daily", "weekly", "monthly", "anomaly", "contract", "renewal", "budget", "balance"}
    result = list(report_items((db, "scope", day, {day.replace(day=1): 100}, {}), None, topics, 10))
    assert {r[0] for r in result} == topics


def test_two_levels(monkeypatch):
    db = Mock()
    assert api.route_case(db, "A", "id", 9999, "normal") == 1
    assert api.route_case(db, "A", "id", 10000, "normal") == 2
    assert api.route_case(db, "A", "id", 0, "high") == 2
    monkeypatch.setattr(api, "access", lambda *a: (db, dict(role="approver")))

    def review(first, actor, admin=False):
        db.query_one.side_effect = [dict(state="pending", author="submitter"), None, dict(levels=2, first_actor=first)]
        return api.review(
            "A", "id", api.Review(text="OK", state="approved"), dict(username=actor, role="admin" if admin else "user")
        )

    assert review(None, "a")["stage"] == "final"
    for actor in ("a", "b"):
        with pytest.raises(HTTPException):
            review("a", actor)
    assert review("a", "b", True)["success"]


@pytest.mark.parametrize("kind", ["erp", "invoice", "cmdb"])
def test_repeat_reconcile(kind):
    from decimal import Decimal

    from web.backend.services.enterprise_sync import Batch, reconcile

    db = Mock()
    db.execute.side_effect = [Mock(rowcount=1), None, Mock(rowcount=0)]
    amount = None if kind == "cmdb" else Decimal(10)
    batch = Batch(kind=kind, period="2026-10", rows=[dict(key=k, amount=amount) for k in ["a", "b"]])
    local = {"a": amount, "c": amount}
    result = reconcile(db, "a", "owner", batch, local)
    assert len(result["differences"]) == 2
    batch.rows.reverse()
    again = reconcile(db, "a", "owner", batch, local)
    assert again["digest"] == result["digest"] and again["repeated"]
    batch.rows.append(batch.rows[0])
    with pytest.raises(HTTPException):
        reconcile(db, "a", "owner", batch, local)


@pytest.mark.parametrize(
    "channel,payload",
    [
        ("grafana", dict(dashboard=dict(uid="a", title="cost"))),
        ("jira", dict(key="a", fields=dict(status=dict(name="open")))),
        ("zentao", dict(id="a", status="doing")),
        ("ldap", dict(userName="a", active=True)),
        ("sso", dict(sub="a")),
    ],
)
def test_external_permissions_and_failure(monkeypatch, channel, payload):
    response = Mock(status_code=200)
    response.json.return_value = payload
    call = Mock(return_value=response)
    monkeypatch.setattr(api.enterprise_connectors.requests, "get", call)
    db = Mock()
    monkeypatch.setattr(api, "database", lambda: db)
    db.query_one.return_value = dict(role="viewer")
    user = dict(username="test")
    with pytest.raises(HTTPException) as denied:
        api.inspect_remote("a", channel, user)
    assert denied.value.status_code == 403 and not call.called
    db.query_one.return_value = dict(role="owner")
    cfg = dict(token="demo", url="https://example.invalid", expected="a")
    monkeypatch.setattr(api, "settings", lambda _: dict(connectors={channel: cfg}))
    assert api.inspect_remote("a", channel, user)["status"]
    assert call.call_args.kwargs["allow_redirects"] is False
    for status in [401, 302, 200]:
        cfg["expected"] = "other"
        response.status_code = status
        with pytest.raises(HTTPException) as failed:
            api.inspect_remote("a", channel, user)
        assert failed.value.status_code == 502


def test_metrics_and_events(monkeypatch):
    db = Mock()
    monkeypatch.setattr(api, "database", lambda: db)
    db.query_one.return_value = dict(role="viewer")
    for fn in [api.prometheus, api.events, api.sync_history]:
        with pytest.raises(HTTPException):
            fn("B", user=dict(username="u"))
    db.query_one.side_effect = [dict(role="auditor"), dict(n=2)]
    db.query.return_value = [dict(state="done", n=1)]
    assert b'cloudlens_cases{state="done"} 1' in api.prometheus("B", dict(username="u")).body


@pytest.mark.parametrize(
    "path,method,body",
    [
        ("summary", "GET", None),
        ("push", "GET", None),
        ("approvals", "GET", None),
        ("resources?day=2026-12-01&provider=aliyun", "GET", None),
        ("approvals/id", "POST", dict(state="approved", text="ok")),
        ("ask", "POST", dict(question="费用")),
    ],
)
def test_app_isolation(monkeypatch, path, method, body):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(api.router)
    client = TestClient(app)
    url = "/api/enterprise/other/v1/" + path
    assert client.request(method, url, json=body).status_code == 401
    db = Mock()
    db.query_one.return_value = None
    monkeypatch.setattr(api, "database", lambda: db)
    app.dependency_overrides[api.get_current_user] = lambda: dict(username="u", role="user")
    assert client.request(method, url, json=body).status_code == 403
    db.execute.assert_not_called()
    db.query_one.return_value = dict(role="viewer", account=None, assigned=0, overdue=0)
    db.query.return_value = []
    assert client.request(method, url, json=body).status_code == (403 if "approvals" in path else 200)


def test_verified_queries_bind_both_account_scopes(monkeypatch):
    from datetime import date

    db = Mock()
    db.query.return_value = []
    monkeypatch.setattr(api, "access", lambda *args: (db, {"account": "local"}))
    monkeypatch.setattr(api, "scope", lambda name: "tenant-key")
    monkeypatch.setattr(api, "ensure_schedule", lambda db: None)
    monkeypatch.setattr(api.enterprise_sync, "reconcile", Mock())
    user = dict(username="u")
    api.compact_summary("org", user)
    api.app_resources("org", date(2026, 1, 1), "aliyun", 0, user)
    api.reconcile_external("org", api.enterprise_sync.Batch(kind="erp", period="2026-01", rows=[]), user)
    joins = [c.args for c in db.query.call_args_list if "JOIN bill_sync_days" in c.args[0]]
    assert len(joins) == 3
    for sql, params in joins:
        assert sql.count("account_id=%s") == 2 and sql.count("%s") == len(params)
        assert params[:2] == ("tenant-key", "tenant-key")
