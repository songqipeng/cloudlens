#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Dashboard API 测试
测试 dashboard 相关 API 端点的功能
"""

import pytest
import sys
from pathlib import Path

# 添加项目根目录到路径
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root))

from fastapi.testclient import TestClient
from web.backend.main import app

from datetime import date
from decimal import Decimal
from unittest.mock import Mock
from web.backend.api.v1 import dashboards
from web.backend.services import dashboard_service, verified_costs
from web.backend.auth_middleware import get_current_user

client = TestClient(app)


@pytest.fixture(autouse=True)
def isolated_admin(monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: {"username": "test", "role": "admin"})
    config = Mock()
    config.get_account.side_effect = lambda name: Mock(name=name) if name == "test_account" else None
    config.list_accounts.return_value = []
    monkeypatch.setattr(dashboards, "ConfigManager", lambda: config)
    context = Mock()
    context.get_last_account.return_value = None
    monkeypatch.setattr(dashboards, "ContextManager", lambda: context)
    result = dict(
        account="test_account",
        total_cost=999,
        idle_count=1,
        total_resources=4,
        resource_breakdown=dict(ecs=2, rds=1, redis=1),
        alert_count=2,
        tag_coverage=85,
        savings_potential=5,
    )
    cache = Mock()
    cache.get.side_effect = lambda resource_type, account_name: (
        result.copy() if resource_type == "dashboard_summary" else []
    )
    monkeypatch.setattr(dashboards, "CacheManager", lambda **kwargs: cache)
    monkeypatch.setattr(dashboard_service, "_update_dashboard_summary_cache", lambda *args, **kwargs: result)
    valid = {date(2026, 11, 1): Decimal("100"), date(2026, 12, 1): Decimal("120")}
    monkeypatch.setattr(verified_costs, "snapshot", lambda config: (None, "test", date(2026, 12, 2), valid, {}))


class TestDashboardAPI:
    """Dashboard API 测试类"""

    def test_get_summary_without_account(self):
        """测试不带账号参数的情况"""
        response = client.get("/api/dashboard/summary")
        assert response.status_code == 400
        assert "Account parameter is required" in response.json()["detail"]

    def test_get_summary_with_invalid_account(self):
        """测试无效账号的情况"""
        response = client.get("/api/dashboard/summary?account=invalid_account_12345")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_get_summary_returns_valid_structure(self):
        """测试返回数据结构是否正确"""
        response = client.get("/api/dashboard/summary?account=test_account")
        assert response.status_code == 200
        assert response.json()["cached"] is True
        data = response.json()["data"]
        assert data["total_cost"] == 120
        assert data["trend_pct"] == 20

        # 检查必需字段
        assert "account" in data
        assert "total_cost" in data
        assert "idle_count" in data
        assert "cost_trend" in data
        assert "trend_pct" in data
        assert "total_resources" in data
        assert "resource_breakdown" in data
        assert "alert_count" in data
        assert "tag_coverage" in data
        assert "savings_potential" in data

        # 检查数据类型
        assert isinstance(data["account"], str)
        assert isinstance(data["total_cost"], (int, float))
        assert isinstance(data["idle_count"], int)
        assert isinstance(data["cost_trend"], str)
        assert isinstance(data["trend_pct"], (int, float))
        assert isinstance(data["total_resources"], int)
        assert isinstance(data["resource_breakdown"], dict)
        assert isinstance(data["alert_count"], int)
        assert isinstance(data["tag_coverage"], (int, float))
        assert isinstance(data["savings_potential"], (int, float))

        # 检查 resource_breakdown 结构
        breakdown = data["resource_breakdown"]
        assert "ecs" in breakdown
        assert "rds" in breakdown
        assert "redis" in breakdown

    def test_get_summary_with_force_refresh(self):
        """测试强制刷新参数"""
        response = client.get("/api/dashboard/summary?account=test_account&force_refresh=true")

        assert response.status_code == 200
        assert response.json()["cached"] is False
        assert response.json()["data"]["total_cost"] == 120

    @pytest.mark.parametrize("resource", ["summary", "trend", "idle"])
    def test_anonymous_requests_denied(self, monkeypatch, resource):
        monkeypatch.delitem(app.dependency_overrides, get_current_user)
        assert client.get("/api/dashboard/" + resource).status_code == 401

    def test_get_trend_without_account(self):
        response = client.get("/api/dashboard/trend")
        assert response.status_code == 200
        assert response.json()["chart_data"] == []
