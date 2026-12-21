from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock
import json
import sqlite3
import subprocess

import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException

from cloudlens.core import backup_manager as backups, enterprise_jobs, ecs_review
from cloudlens.core.billing import planning
from web.backend import enterprise
from web.backend.api.v1 import operations as routes
from web.backend.services import operations


def test_encrypted_daily_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_TYPE", "sqlite")
    monkeypatch.setenv("CLOUDLENS_DAILY_BACKUP", "1")
    monkeypatch.setenv("SQLITE_DB_PATH", str(tmp_path / "fixture.db"))
    monkeypatch.setattr(backups, "get_encryption", lambda: SimpleNamespace(cipher=Fernet(Fernet.generate_key())))
    manager = backups.BackupManager(tmp_path / "backups")
    monkeypatch.setattr(backups, "BACKUP_DATA_DIRS", [])
    monkeypatch.setattr(backups, "_backup_manager", manager)
    with sqlite3.connect(tmp_path / "fixture.db") as db:
        db.execute("CREATE TABLE bills(amount INTEGER)")
        db.execute("INSERT INTO bills VALUES(123)")
    db.close()
    assert backups.backup_status()["overdue"]
    backups.scheduled_backup()
    backups.scheduled_backup()
    assert not backups.backup_status()["overdue"]
    (archive,) = manager.backup_dir.glob("*.tar.gz")
    assert archive.stat().st_mode & 0o777 == 0o600
    monkeypatch.setenv("SQLITE_DB_PATH", str(tmp_path / "restored.db"))
    manager.restore_backup(archive, restore_files=False)
    with sqlite3.connect(tmp_path / "restored.db") as db:
        assert db.execute("SELECT * FROM bills").fetchall() == [(123,)]
    db.close()


def test_dump_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_TYPE", "mysql")
    monkeypatch.setenv("MYSQL_PASSWORD", "fixture-only")
    run = Mock(side_effect=subprocess.CalledProcessError(1, "mysqldump"))
    monkeypatch.setattr(backups.subprocess, "run", run)
    manager = backups.BackupManager(tmp_path, encrypt=False)
    with pytest.raises(subprocess.CalledProcessError):
        manager.create_backup(include_files=False)
    assert not list(tmp_path.iterdir())
    assert "fixture-only" not in repr(run.call_args.args)
    with pytest.raises(ValueError):
        manager.create_backup("../outside")


def test_driver_batch_and_missing_day():
    db = Mock()
    days = {date(2026, 12, 15), date(2026, 12, 16)}
    bills = [
        dict(
            day="2026-12-16",
            product="ecs",
            instance=i,
            item="SubscriptionOrder",
            subscription="Subscription",
            amount=Decimal(100),
        )
        for i in ("one", "two")
    ]
    db.query.return_value = bills
    db.query_one.return_value = {
        "details": [dict(**r, parent="P", sub=r["instance"], paid="12:00", start="", end="") for r in bills]
    }
    result = operations.daily_drivers((db, "key", None, days, None), max(days))
    assert "上涨主因 · 批量续订" in result["advice"][0]
    assert result["delta"] == 200
    with pytest.raises(HTTPException):
        operations.daily_drivers((db, "key", None, days, None), min(days))


@pytest.mark.parametrize("channel", ["feishu", "dingtalk"])
def test_signed_robot(monkeypatch, channel):
    post = Mock()
    post.return_value.status_code = 200
    post.return_value.json.return_value = {"code": 0}
    monkeypatch.setattr(enterprise_jobs.requests, "post", post)
    dest = {"url": "https://example.invalid/robot?key=fixture", "secret": "fixture-only"}
    enterprise_jobs.send(channel, dest, dict(org="demo", id=1, action="case.done", detail="example"))
    assert "fixture-only" not in str(post.call_args)
    if channel == "dingtalk":
        assert "&timestamp=" in post.call_args.args[0] and "&sign=" in post.call_args.args[0]
    else:
        assert post.call_args.kwargs["json"]["sign"]
    assert post.call_args.kwargs["allow_redirects"] is False


@pytest.mark.parametrize("action", ["add", "remove"])
def test_marker(monkeypatch, action):
    cfg = SimpleNamespace(name="demo", provider="aliyun")
    policy = dict(account="demo", region="cn-hangzhou", instances=["i-abcdef"])
    monkeypatch.setenv("CLOUDLENS_INTEGRATIONS", json.dumps({"tenant": {"ecs_review": policy}}))
    client = Mock()
    target = "cn-hangzhou/i-abcdef"
    with pytest.raises(ValueError):
        ecs_review.apply("other", cfg, target, action, client)
    client.do_action_with_exception.assert_not_called()
    tag = dict(TagKey="cloudlens-review-tenant", TagValue="pending", ResourceId="i-abcdef")
    empty, full = [json.dumps({"TagResources": {"TagResource": v}}) for v in [[], [tag]]]
    mock = client.do_action_with_exception
    mock.side_effect = [empty, "{}", full, full] if action == "add" else [full, "{}", empty, empty]
    assert ecs_review.apply("tenant", cfg, target, action, client) == "verified"
    assert ecs_review.apply("tenant", cfg, target, action, client) == "already"
    assert mock.call_count == 4
    assert mock.call_args_list[1].args[0].get_query_params()["ResourceId.1"] == "i-abcdef"
    mock.side_effect = [full.replace("pending", "external")]
    with pytest.raises(ValueError):
        ecs_review.apply("tenant", cfg, target, action, client)


def test_marker_requires_assignment(monkeypatch):
    db = Mock()
    monkeypatch.setattr(enterprise, "access", lambda *a: (db, {}))
    db.query_one.side_effect = [dict(state="approved", reviewer="a", origin="ecs:add:key:uid"), None]
    with pytest.raises(HTTPException) as exc:
        enterprise.review("org", "uid", enterprise.Review(state="done", text="ok"), dict(username="b"))
    assert exc.value.status_code == 409
    db.execute.assert_not_called()


def test_recheck_and_scope(monkeypatch):
    r = dict(
        product="ecs", instance="i", day="2026-02-01", code="vm", part="cpu", amount=Decimal(90), gross=Decimal(100)
    )
    c = dict(
        effective_from="2026-01-01",
        effective_to="2026-12-31",
        rules={"price_terms": [dict(code="vm", target="cpu", duration="不限时长", payable=v) for v in (0.4, 0.8)]},
    )
    assert "冲突" in planning.audit([r], [c])[0]["reason"]
    monkeypatch.setattr(routes, "args", lambda account: ((None, "scope"), None))
    monkeypatch.setattr(operations, "contract_audit", lambda *a: [dict(subject="abc", difference="10")])
    write = Mock()
    monkeypatch.setattr(operations, "put", write)
    body = routes.DiscountReview(subject="old", rev=0, state="excluded", note="ticket")
    with pytest.raises(HTTPException):
        routes.resolve_discount("test", "2026-02", body, "a")
    write.assert_not_called()
    body.subject = "abc"
    routes.resolve_discount("test", "2026-02", body, "a")
    assert write.call_args.args[5]["evidence"]["difference"] == "10"


@pytest.mark.parametrize(
    "provider,url",
    [
        ("aws", "https://demo.s3.us-east-1.amazonaws.com/data.csv.gz"),
        ("azure", "https://demo.blob.core.windows.net/charges/data.csv.gz"),
    ],
)
def test_export_gzip(provider, url, monkeypatch):
    import gzip
    from unittest.mock import MagicMock

    get = MagicMock()
    response = get.return_value.__enter__.return_value
    response.status_code = 200
    response.iter_content.return_value = [gzip.compress(b"\xef\xbb\xbfaccount,amount\nexample,75")]
    monkeypatch.setattr(enterprise_jobs.requests, "get", get)
    assert enterprise_jobs.fetch(provider, url) == "account,amount\nexample,75"
    response.iter_content.return_value = [gzip.compress(b"0" * 3000001)]
    with pytest.raises(ValueError):
        enterprise_jobs.fetch(provider, url)
