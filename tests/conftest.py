"""Defaults for the legacy standalone local smoke scripts when collected by pytest."""

import os
import pytest


@pytest.fixture
def account():
    return os.getenv("E2E_AUTH_ACCOUNT", "cf")


@pytest.fixture
def account_name(account):
    return account


@pytest.fixture
def resource_type():
    return "ecs"


@pytest.fixture
def endpoint():
    return "/health"


@pytest.fixture(params=["config", "query", "analyze"])
def cmd(request):
    return "cl " + request.param


@pytest.fixture
def description(cmd):
    return cmd + " module"
