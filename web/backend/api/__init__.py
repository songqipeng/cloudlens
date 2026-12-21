"""Importing one endpoint must not initialize unrelated services."""
from functools import lru_cache
from importlib import import_module

from fastapi import APIRouter

MODULES = (
    "accounts", "resources", "costs", "billing", "discounts", "security",
    "budgets", "alerts", "reports", "tags", "dashboards", "optimization",
    "operations", "disk_review", "savings_tasks", "contracts", "cost_allocation", "ai", "chatbot", "anomaly",
)


@lru_cache(maxsize=1)
def get_api_router() -> APIRouter:
    router = APIRouter()
    for name in MODULES:
        module = import_module(f".v1.{name}", __name__)
        router.include_router(module.router, tags=[name.replace("_", "-")])
    return router


def __getattr__(name):
    if name == "api_router":
        return get_api_router()
    raise AttributeError(name)


__all__ = ["api_router", "get_api_router"]
