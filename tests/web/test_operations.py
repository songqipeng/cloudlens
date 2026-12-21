from datetime import date
from decimal import Decimal as D
from inspect import signature
from unittest.mock import Mock
from io import BytesIO

import pytest
from fastapi import HTTPException
from openpyxl import load_workbook
from cloudlens.core.billing import planning as p
from cloudlens.core import enterprise_jobs as jobs
from cloudlens.core.cache.decorators import _request_key
from web.backend import enterprise
from web.backend.services.operations import export_statements, bounds, put
from web.backend.api.v1.operations import lock


def test_budget_and_forecast():
    assert sum(p.spread(D("100.01"), [1] * 12)) == D("100.01")
    with pytest.raises(ValueError):
        p.spread(D("1"), [0] * 12)
    data = {"2026-%02d" % i: v for i, v in enumerate([31, 28, 31, 30, 31, 30, 500], 1)}
    f = p.rolling(data, date(2026, 7, 1))
    assert f["months"][0] == {"month": "2026-08", "amount": 31}
    assert f["errors"]["median"] == 0 and f["tests"] == 3
    del data["2026-05"]
    assert not p.rolling(data, date(2026, 7, 1))["months"]


def test_contract_evidence():
    term = dict(code="foo", target="流量", duration="1年", payable="0.5")
    c = dict(effective_from="2026-01-01", effective_to="2026-12-31", rules=dict(price_terms=[term]))
    r = dict(
        day="2026-02-01",
        code="foo",
        product="x",
        instance="r",
        part="流量",
        period=12,
        unit="Month",
        amount=D("51"),
        gross=D("100"),
    )
    assert p.audit([r, r], [c])[0]["difference"] == 2
    assert p.match_rate(dict(r, part=None), [c])[0] == "scope"
    assert p.match_rate(dict(r, amount=D("50.01")), [c])[0] == "within"
    assert p.match_rate(dict(r, period=1), [c])[0] == "scope"
    assert p.match_rate(dict(r, day="2027-01-01"), [c])[0] == "outside"
    c["rules"]["price_terms"].append(dict(term, payable="0.4"))
    assert p.match_rate(r, [c])[0] == "scope"


def test_ownership_and_report():
    targets = [dict(project="x", department="=1+1", percent="75"), dict(project="y", department="z", percent="25")]
    rules = [dict(field_name="product_name", source_value="shared", targets=targets)]
    allocation = p.distribute(
        [dict(product_name="shared", amount=D("5")), dict(product_name="other", amount=-1)], rules
    )
    assert all(sum(r["amount"] for r in group) == 4 for group in allocation.values())
    data = [
        dict(
            period="2026-12",
            cost=2,
            official=False,
            booked=4,
            net=None,
            invoiced=None,
            unit_cost=None,
            allocation=allocation,
            products=[],
        )
    ]
    sheet = load_workbook(BytesIO(export_statements(data, "xlsx"))).active
    assert sheet["C7"].data_type == "s" and sheet["D7"].value == 3.75
    assert export_statements(data, "pdf").startswith(b"%PDF")


def test_version_and_lock():
    db = Mock()
    db.query_one.return_value = {"n": 2}
    with pytest.raises(HTTPException) as exc:
        put(db, "A", "annual", "2026", 1, {}, "x")
    assert exc.value.status_code == 409
    db.execute.assert_not_called()
    with pytest.raises(HTTPException):
        lock(db, "A", "2026-01")
    with pytest.raises(HTTPException):
        bounds("2024-15")
    assert bounds("2024-02")[1].day == 29


@pytest.mark.parametrize("channel", ["dingtalk", "wecom", "feishu", "webhook"])
def test_no_redirect_or_false_success(monkeypatch, channel):
    call = Mock(return_value=Mock(status_code=302))
    monkeypatch.setattr(jobs.requests, "post", call)
    with pytest.raises(ValueError):
        jobs.send(channel, "https://example.invalid", dict(id=1, action="case.submit", org="A", detail="sample"))
    assert call.call_args.kwargs["allow_redirects"] is False
    with pytest.raises(ValueError):
        jobs.fetch("aws", "https://other.invalid/exports")


def test_executor_and_rollback(monkeypatch):
    db = Mock()
    monkeypatch.setattr(enterprise, "access", lambda *args: (db, {}))
    db.query_one.side_effect = [dict(state="approved", reviewer="a"), dict(owner="b")]
    with pytest.raises(HTTPException) as exc:
        enterprise.review("A", "1", enterprise.Review(state="done", text="run"), dict(username="c"))
    assert exc.value.status_code == 403
    db.query_one.side_effect = [dict(threshold=90), dict(n=11)]
    with pytest.raises(HTTPException):
        enterprise.apply_rule(db, "A", "1", dict(applied=10, prior=100, proposed=90, reverted=False), "x", True)
    db.execute.assert_not_called()


def test_cache_length():
    def get(account, months):
        pass

    keys = [_request_key(signature(get), "discounts_subscription_types", True, ("a", n), {})[2] for n in [3, 6]]
    assert len(set(keys)) == 2 and max(map(len, keys)) <= 50


@pytest.mark.parametrize(
    "provider,url",
    [
        ("azure", "https://sample.blob.core.windows.net/export/list.csv"),
        ("aws", "https://sample.s3.us-east-1.amazonaws.com/list.csv"),
    ],
)
def test_scheduled_pull(monkeypatch, provider, url):
    from cloudlens.core.enterprise import FIELDS

    db = Mock()
    response = Mock(status_code=200)
    response.iter_content.return_value = [
        (",".join(FIELDS[provider]) + "\n").encode(),
        b"acct,l-01,2025-02-03,VM,east,r-12,5.12,usd",
    ]
    req = Mock()
    req.return_value.__enter__ = Mock(return_value=response)
    req.return_value.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(jobs.requests, "get", req)
    monkeypatch.setattr(jobs, "settings", lambda org: {"exports": {provider: url}})
    assert jobs.pull(db, "demo", provider, "scheduler") == 1
    assert req.call_args.kwargs["allow_redirects"] is False
    row = db.executemany.call_args.args[1][0]
    assert row[:4] == ("demo", provider, "acct", "l-01")
    assert row[-2:] == (D("5.12"), "USD")
    db.commit.assert_called_once()


def test_email_and_retry_cursor(monkeypatch):
    smtp = Mock()
    client = Mock()
    smtp.return_value.__enter__ = Mock(return_value=client)
    smtp.return_value.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(jobs.smtplib, "SMTP_SSL", smtp)
    db = Mock()
    dest = dict(host="mail.example.invalid", user="service", password="fake", to="finance@example.invalid")
    dest["from"] = "ops@example.invalid"
    row = dict(org="demo", action="case.overdue", detail="sample", id=6)
    db.query_one.side_effect = [dict(last_id=5), row]
    client.send_message.side_effect = TimeoutError
    with pytest.raises(TimeoutError):
        jobs.deliver(db, "demo", "email", dest)
    db.rollback.assert_called_once()
    assert db.execute.call_count == 1
    client.send_message.side_effect = None
    db.query_one.side_effect = [dict(last_id=5), row, dict(last_id=6), None]
    jobs.deliver(db, "demo", "email", dest)
    assert db.execute.call_args.args[1] == (6, "demo", "email")
    assert client.send_message.call_count == 2


def test_escalate_only_once(monkeypatch):
    db = Mock()
    db.query.return_value = [dict(org="org", id="one")]
    db.query_one.side_effect = [dict(state="approved"), dict(owner="ops"), dict(state="approved"), None]
    record = Mock()
    monkeypatch.setattr(jobs, "event", record)
    jobs.escalate(db, date(2026, 1, 5))
    jobs.escalate(db, date(2026, 1, 5))
    record.assert_called_once()
    assert record.call_args.args[1:4] == ("org", "system", "case.overdue")


def test_month_end_draft(monkeypatch):
    from web.backend.services import operations as ops

    db = Mock()
    db.query_one.side_effect = [None, None, dict(rev=1)]
    snap = (db, "demo", date(2026, 1, 1), {date(2025, 12, 31): 1}, {})
    monkeypatch.setattr(ops, "context", lambda _: snap)
    data = dict(official=True, complete=True, net=0, cash_through="2025-12-30")
    monkeypatch.setattr(ops, "statement", lambda *args: data)
    publish = Mock()
    monkeypatch.setattr(ops, "put", publish)
    ops.prepare_month(None)
    publish.assert_not_called()
    data["cash_through"] = "2025-12-31"
    ops.prepare_month(None)
    ops.prepare_month(None)
    publish.assert_called_once_with(db, "demo", "draft", "2025-12", 0, data, "scheduler")


def test_compact_summary_membership(monkeypatch):
    db = Mock()
    db.query_one.side_effect = [None, {"role": "viewer", "account": None}, {"assigned": 0, "overdue": 0}]
    db.query.return_value = []
    monkeypatch.setattr(enterprise, "database", lambda: db)
    user = {"role": "user", "username": "reader"}
    with pytest.raises(HTTPException) as exc:
        enterprise.compact_summary("other", user)
    assert exc.value.status_code == 403
    result = enterprise.compact_summary("org", user)
    assert result["version"] == 1 and result["org"] == "org"
    assert db.query.call_args.args[1][0] == "org" and db.query_one.call_args.args[1][-1] == "reader"


def test_readiness_checks_use_current_adapters(monkeypatch):
    import asyncio
    import json
    from web.backend import health
    from cloudlens.core.database import DatabaseFactory
    from cloudlens.core.config import ConfigManager
    from cloudlens.core.cache import CacheManager

    db = Mock()
    db.db_type = "mysql"
    db.query_one.return_value = {"test": 1}
    monkeypatch.setattr(DatabaseFactory, "create_adapter", lambda name: db)
    monkeypatch.setattr(ConfigManager, "list_accounts", lambda self: [])
    monkeypatch.setattr(CacheManager, "set", lambda *args, **kwargs: None)
    monkeypatch.setattr(CacheManager, "get", lambda *args, **kwargs: {"test": True})
    response = asyncio.run(health.readiness_check())
    assert response.status_code == 200
    assert all(item["status"] == "ok" for item in json.loads(response.body)["checks"].values())
    db.query_one.side_effect = RuntimeError("sensitive value")
    failed = asyncio.run(health.readiness_check())
    assert failed.status_code == 503 and b"sensitive value" not in failed.body


def test_preview_changes_and_currency_switch():
    db = Mock()
    db.query.return_value = [
        dict(
            source="s",
            line_id=i,
            day=date(2026, 1, 1),
            product="VM",
            region="cn",
            resource="x",
            amount=D("8"),
            currency="USD",
        )
        for i in ("1", "2")
    ]
    rows = [
        ("demo", "aws", "s", i, date(2026, 1, 1), "VM", "cn", "x", D(v), c)
        for i, v, c in [("1", "8", "USD"), ("2", "10", "CNY"), ("3", "-2", "USD")]
    ]
    result = jobs.preview_rows(db, "demo", "aws", rows)
    assert result["delta"] == {"CNY": "10", "USD": "-10"}
    assert result["created"] == result["changed"] == result["unchanged"] == 1
    assert db.query.call_args.args[1][:2] == ("demo", "aws")
    db.execute.assert_not_called()
    db.executemany.assert_not_called()


def test_integration_check_no_secrets_or_network(monkeypatch):
    import json

    monkeypatch.setenv(
        "CLOUDLENS_INTEGRATIONS",
        json.dumps(
            {"org": {"channels": {"webhook": "https://example.invalid/SECRET", "email": {"password": "SECRET"}}}}
        ),
    )
    access = Mock()
    monkeypatch.setattr(enterprise, "access", access)
    network = Mock()
    monkeypatch.setattr(jobs.requests, "post", network)
    data = enterprise.check_integrations("org", {"username": "audit"})
    access.assert_called_once_with("org", {"username": "audit"}, "events")
    assert "SECRET" not in json.dumps(data)
    assert len(data["examples"]) == 5
    assert {r["name"]: r["status"] for r in data["checks"]}["email"] == "配置格式有误"
    network.assert_not_called()
    monkeypatch.setenv("CLOUDLENS_INTEGRATIONS", "{")
    assert jobs.settings("org")["invalid"]


def test_preview_rejects_linked_aliyun(monkeypatch):
    db = Mock()
    monkeypatch.setattr(enterprise, "access", lambda *args: (db, {"account": "bound"}))
    with pytest.raises(HTTPException) as exc:
        enterprise.preview_upload("org", enterprise.Upload(provider="aliyun", csv=""), {})
    assert exc.value.status_code == 409
    db.query.assert_not_called()
