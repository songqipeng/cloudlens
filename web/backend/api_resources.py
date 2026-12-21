"""Compatibility imports. New code uses web.backend.api.v1.resources."""
from web.backend.api.v1 import resources as _impl

router = _impl.router
list_resources = _impl.list_resources
get_resource_detail = _impl.get_resource_detail
get_resource_metrics = _impl.get_resource_metrics
export_resources = _impl.export_resources
__all__ = ['router', 'list_resources', 'get_resource_detail', 'get_resource_metrics', 'export_resources']


def __getattr__(name):
    return getattr(_impl, name)
