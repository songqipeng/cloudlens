"""Compatibility imports. New code uses web.backend.api.v1.budgets."""
from web.backend.api.v1 import budgets as _impl

router = _impl.router
AlertThresholdRequest = _impl.AlertThresholdRequest
BudgetRequest = _impl.BudgetRequest
list_budgets = _impl.list_budgets
get_budget = _impl.get_budget
create_budget = _impl.create_budget
update_budget = _impl.update_budget
delete_budget = _impl.delete_budget
get_budget_status = _impl.get_budget_status
get_budget_trend = _impl.get_budget_trend
__all__ = ['router', 'AlertThresholdRequest', 'BudgetRequest', 'list_budgets', 'get_budget', 'create_budget', 'update_budget', 'delete_budget', 'get_budget_status', 'get_budget_trend']


def __getattr__(name):
    return getattr(_impl, name)
