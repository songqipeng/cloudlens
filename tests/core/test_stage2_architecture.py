"""Offline checks for shared services and compatibility imports."""

from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from threading import Barrier
from unittest.mock import Mock, patch

import pytest
from click.testing import CliRunner

from cloudlens.cli.commands.bill_cmd import bill
from cloudlens.core.aps_scheduler import APSTaskScheduler
from cloudlens.core.bill_storage import BillStorageManager
from cloudlens.core.cache.decorators import SmartCache, cache_async_response, cache_response
from cloudlens.core.config import CloudAccount
from cloudlens.core.database import DatabaseFactory, MySQLAdapter
from cloudlens.core.provider_factory import get_provider
from cloudlens.core.scheduler import TaskScheduler
from cloudlens.core.services.analysis_service import AnalysisService
from cloudlens.runtime_config import load_environment, mysql_config
from web.backend.api import get_api_router
from web.backend.services.cost_service import CostService


def test_routes_and_compatibility():
    assert get_api_router() is get_api_router()
    aliases = {
        "cost": "costs",
        "resources": "resources",
        "security": "security",
        "tags": "tags",
        "config": "accounts",
        "ai_optimizer": "ai",
        "dashboards": "dashboards",
        "budgets": "budgets",
        "optimization": "optimization",
        "alerts": "alerts",
        "cost_allocation": "cost_allocation",
        "discounts": "discounts",
    }
    for old, new in aliases.items():
        legacy = import_module(f"web.backend.api_{old}")
        canonical = import_module(f"web.backend.api.v1.{new}")
        assert legacy.router is canonical.router
        for export in legacy.__all__:
            assert getattr(legacy, export) is getattr(canonical, export)


def test_config_and_pool_identity(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("MYSQL_PORT", "3307")
    monkeypatch.delenv("CLOUDLENS_DATABASE__MYSQL_PORT", raising=False)
    monkeypatch.delenv("CLOUDLENS_DATABASE__MYSQL_HOST", raising=False)
    (tmp_path / ".env").write_text("MYSQL_PORT=4444\nCLOUDLENS_DATABASE__MYSQL_HOST='primary'\n")
    (tmp_path / ".env.local").write_text("CLOUDLENS_DATABASE__MYSQL_HOST=local\n")
    load_environment(tmp_path)
    assert mysql_config()["port"] == 3307
    assert mysql_config()["host"] == "local"
    assert mysql_config(host="explicit")["host"] == "explicit"
    monkeypatch.setattr(DatabaseFactory, "_adapters", {})
    db = DatabaseFactory.create_adapter("mysql", user="a", password="one")
    assert db is DatabaseFactory.create_adapter("mysql", user="a", password="one")
    assert db is not DatabaseFactory.create_adapter("mysql", user="a", password="two")
    assert db is not DatabaseFactory.create_adapter("mysql", user="b", password="one")


def test_import_rolls_back_all_batches():
    storage = BillStorageManager()
    storage._db = db = MySQLAdapter({})
    db.pool = Mock()
    conn = db.pool.get_connection.return_value
    conn.cursor.return_value.executemany.side_effect = [None, RuntimeError("second batch")]
    with pytest.raises(RuntimeError, match="second batch"):
        storage.insert_bill_items("test", "2026-09", [{}] * 1001)
    db.pool.get_connection.assert_called_once()
    conn.commit.assert_not_called()
    conn.rollback.assert_called_once()
    conn.close.assert_called_once()
    assert db.conn is None


def test_transactions_isolated_across_threads():
    db = MySQLAdapter({})
    db.pool = Mock()
    db.pool.get_connection.side_effect = [Mock(), Mock()]
    barrier = Barrier(2)

    def transaction(i):
        db.begin_transaction()
        connection = db.conn
        barrier.wait(timeout=3)
        db.execute("UPDATE sample SET n=?", (i,))
        db.commit()
        connection.commit.assert_called_once()
        connection.cursor.return_value.execute.assert_called_once_with("UPDATE sample SET n=%s", (i,))
        return connection

    with ThreadPoolExecutor(2) as executor:
        left, right = executor.map(transaction, range(2))
    assert left is not right


@pytest.mark.parametrize("cloud", ["tencent", "aliyun"])
def test_provider_and_region_selection(cloud):
    config = CloudAccount("demo", cloud, "sample", "sample", "configured")
    with patch.object(AnalysisService, "_get_all_regions", return_value=["a", "b"]) as discover:
        assert AnalysisService.regions_for(config) == (["a", "b"] if cloud == "aliyun" else ["configured"])
        assert discover.called == (cloud == "aliyun")
    provider = get_provider(config, "override")
    assert provider.provider_name == cloud
    assert provider.region == "override"
    assert config.region == "configured"


def test_schedule_config_and_isolation(tmp_path):
    path = tmp_path / "jobs.yaml"
    path.write_text("""schedules:
  - {name: active, command: example, unit: minutes, interval: 10}
  - {name: disabled, command: example, interval: 1, enabled: false}
  - {name: invalid, command: example, interval: 0}
  - {name: nightly, command: example, cron: '0 3 * * *'}
""")
    a, b = TaskScheduler(str(path)), TaskScheduler(str(path))
    a.setup_schedules()
    b.setup_schedules()
    assert a.scheduler.jobs != b.scheduler.jobs
    assert len(a.scheduler.jobs) == len(b.scheduler.jobs) == 1
    assert [j["name"] for j in a.cron_jobs] == ["nightly"]
    background = APSTaskScheduler(str(path))
    background.setup_jobs()
    assert {j.id for j in background.scheduler.get_jobs()} == {"active", "nightly"}


@pytest.mark.asyncio
async def test_cache_argument_binding_and_failure_policy():
    with patch("cloudlens.core.cache.CacheManager") as manager:
        cache = manager.return_value
        cache.get.return_value = None

        @cache_response()
        def fetch(account, month, force_refresh=False):
            return {"success": True}

        fetch("a", "2026-01")
        first = cache.get.call_args
        fetch(account="a", month="2026-01")
        assert first == cache.get.call_args
        fetch("a", "2026-02")
        assert first != cache.get.call_args
        fetch("b", "2026-01", True)
        assert cache.get.call_count == 3
        assert cache.set.call_args.kwargs["account_name"] == "b"

        @cache_async_response()
        async def fail(account):
            return {"success": False}

        await fail("a")
        assert cache.set.call_count == 4
        SmartCache().invalidate("key", "a")
        cache.clear.assert_called_once_with(resource_type="key", account_name="a")


def test_cost_service_preserves_zero_and_refunds():
    repo, cache = Mock(), Mock()
    cache.get.return_value = None
    service = CostService(repo, cache)
    config = CloudAccount("demo", "aliyun", "example")
    repo.get_billing_overview.return_value = {"total_pretax": 0}
    assert service.totals(config, "2026-09")["total_pretax"] == 0
    repo.get_provider_rows.assert_not_called()
    repo.get_provider_rows.return_value = [
        {"ProductCode": "ecs", "PretaxAmount": "10.015"},
        {"ProductCode": "rds", "PretaxAmount": "-2.015"},
    ]
    data = service.breakdown(service.totals(config, "2026-09", True))
    assert data["total"] == 8
    assert data["by_type"] == {"ecs": 10.02, "rds": -2.02}


def test_cli_local_overview():
    with (
        patch("cloudlens.core.config.ConfigManager.get_account") as account,
        patch("cloudlens.core.billing.overview.DatabaseFactory.create_adapter") as adapter,
    ):
        account.return_value = CloudAccount("demo", "aliyun", "sample")
        adapter.return_value.query.return_value = [("Compute", "ecs", "Postpaid", "-1.25")]
        result = CliRunner().invoke(bill, ["overview", "-a", "demo", "--month", "2026-09"])
        assert result.exit_code == 0, result.output
        assert "-1.25" in result.output


def test_calendar_comparison_caps_short_months_and_preserves_zero():
    from datetime import datetime

    analyzer, service = Mock(), CostService(repository=Mock(), cache=Mock())
    service.totals = Mock(return_value={"total_pretax": 280})
    config = CloudAccount("demo", "aliyun", "example")
    analyzer.get_real_cost_from_bills.return_value = {"error": "missing"}
    assert service.comparable_cost(config, analyzer, datetime(2025, 2, 1), 31) == 280
    assert analyzer.get_real_cost_from_bills.call_args.kwargs["end_date"] == "2025-02-28"
    analyzer.get_real_cost_from_bills.return_value = {"chart_data": {"costs": [10, -10]}}
    assert service.comparable_cost(config, analyzer, datetime(2024, 2, 1), 29) == 0
    assert analyzer.get_real_cost_from_bills.call_args.kwargs["end_date"] == "2024-02-29"
    service.totals.assert_called_once()


def test_attribution_does_not_match_partial_account():
    from cloudlens.core.cost_attribution import CostAttributionEngine

    db = Mock()
    db.query_one.return_value = None
    assert CostAttributionEngine(db).resolve_account_id("prod_%", "sample") is None
    assert all("LIKE" not in call.args[0] for call in db.query_one.call_args_list)
