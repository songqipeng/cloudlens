"""Offline enterprise contract and tenant boundary checks."""

from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from cloudlens.core.enterprise import FIELDS, normalize, decision, automate
from web.backend import enterprise
from web.backend.auth_middleware import get_current_user
from web.backend.main import app


@pytest.mark.parametrize("provider", FIELDS)
def test_normalization(provider):
    header = ",".join(FIELDS[provider])
    row = "source,unique-id,2026-12-15T00:00:00Z,vm,region,resource,-1.234567890123,usd"
    result = normalize("tenant", provider, header + "\n" + row, date(2026, 12, 16))
    assert result[0][:3] == ("tenant", provider, "source")
    assert result[0][-2:] == (Decimal("-1.234567890123"), "USD")
    for bad in [row + "\n" + row, row.replace("-1.234567890123", "NaN"), row.replace("2026", "2030")]:
        with pytest.raises(ValueError):
            normalize("tenant", provider, header + "\n" + bad, date(2026, 12, 16))


def test_feature_window_excludes_target_day():
    end = date(2026, 12, 16)
    daily = {end - timedelta(days=i): 100 + i for i in range(40)}
    before = decision(daily)
    daily[end] = 100000
    assert decision(daily)["expected"] == before["expected"]
    del daily[end - timedelta(days=3)]
    assert decision(daily) is None


def test_api_denies_global_and_other_org(monkeypatch):
    client = TestClient(app)
    assert client.get("/api/accounts").status_code == 401
    assert client.get("/api/enterprise").status_code == 401
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: {"username": "alice", "role": "user"})
    db = Mock()
    monkeypatch.setattr(enterprise, "database", lambda: db)
    db.query_one.return_value = None
    assert client.get("/api/accounts").status_code == 403
    assert client.get("/api/enterprise/other").status_code == 403
    db.query_one.return_value = {"role": "viewer"}
    assert client.post("/api/enterprise/one/cases", json={"text": "change"}).status_code == 403
    assert client.get("/api/enterprise/one/events").status_code == 403
    db.execute.assert_not_called()


@pytest.mark.parametrize(
    "state,author,reviewer,current,code",
    [
        ("approved", "me", None, "pending", 403),
        ("done", "other", "me", "approved", 403),
        ("approved", "other", None, "rejected", 409),
        ("done", "other", None, "pending", 409),
    ],
)
def test_approval_separation(monkeypatch, state, author, reviewer, current, code):
    db = Mock()
    monkeypatch.setattr(enterprise, "database", lambda: db)
    db.query_one.side_effect = [{"role": "owner"}, {"author": author, "reviewer": reviewer, "state": current}]
    with pytest.raises(HTTPException) as caught:
        enterprise.review(
            "org", "id", enterprise.Review(state=state, text="reason"), {"username": "me", "role": "user"}
        )
    assert caught.value.status_code == code
    db.rollback.assert_called_once()
    db.execute.assert_not_called()


def test_repeated_governance():
    db = Mock()
    db.query_one.side_effect = [{"threshold": 100}, None, {"threshold": 100}, {"id": "already"}]
    db.query.return_value = [{"date": "2026-12-16", "increase_amount": 300}]
    assert automate(db, "org", "scope", date(2026, 12, 17)) == 1
    assert automate(db, "org", "scope", date(2026, 12, 17)) == 0
    assert db.execute.call_count == 2


@pytest.mark.parametrize("role,grants", [
    ("viewer", {"read"}),
    ("analyst", {"read", "import", "submit"}),
    ("approver", {"read", "approve", "audit"}),
    ("operator", {"read", "execute"}),
    ("auditor", {"read", "audit", "events"}),
    ("owner", {"read", "import", "submit", "approve", "execute", "audit", "events", "manage"}),
])
def test_member_permissions_by_tenant(monkeypatch, role, grants):
    db = Mock()
    user = {"username": "alice", "role": "user"}
    monkeypatch.setattr(enterprise, "database", lambda: db)

    def membership(sql, params):
        assert "m.username=%s" in sql and "o.id=%s" in sql
        return {"role": role if params == ("alice", "own") else None}

    db.query_one.side_effect = membership
    for tenant in ("own", "other"):
        for action in ("read", "import", "submit", "approve", "execute", "audit", "events", "manage", "unknown"):
            if tenant == "own" and action in grants:
                assert enterprise.access(tenant, user, action)[1]["role"] == role
            else:
                with pytest.raises(HTTPException) as denied:
                    enterprise.access(tenant, user, action)
                assert denied.value.status_code == 403
    db.execute.assert_not_called()
