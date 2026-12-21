"""Compatibility imports. New code uses web.backend.api.v1.costs."""
from web.backend.api.v1 import costs as _impl

router = _impl.router
get_cost_overview = _impl.get_cost_overview
get_cost_breakdown = _impl.get_cost_breakdown
get_budget = _impl.get_budget
set_budget = _impl.set_budget
__all__ = ['router', 'get_cost_overview', 'get_cost_breakdown', 'get_budget', 'set_budget']


def __getattr__(name):
    return getattr(_impl, name)
