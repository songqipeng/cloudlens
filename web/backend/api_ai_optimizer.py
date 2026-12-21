"""Compatibility imports. New code uses web.backend.api.v1.ai."""
from web.backend.api.v1 import ai as _impl

router = _impl.router
get_optimization_suggestions = _impl.get_optimization_suggestions
predict_cost = _impl.predict_cost
analyze_resource = _impl.analyze_resource
__all__ = ['router', 'get_optimization_suggestions', 'predict_cost', 'analyze_resource']


def __getattr__(name):
    return getattr(_impl, name)
