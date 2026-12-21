"""Compatibility imports. New code uses web.backend.api.v1.optimization."""
from web.backend.api.v1 import optimization as _impl

router = _impl.router
get_optimization_suggestions = _impl.get_optimization_suggestions
__all__ = ['router', 'get_optimization_suggestions']


def __getattr__(name):
    return getattr(_impl, name)
