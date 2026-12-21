"""Compatibility imports. New code uses web.backend.api.v1.security."""
from web.backend.api.v1 import security as _impl

router = _impl.router
get_security_overview = _impl.get_security_overview
get_security_checks = _impl.get_security_checks
get_cis_benchmarks = _impl.get_cis_benchmarks
trigger_deep_scan = _impl.trigger_deep_scan
__all__ = ['router', 'get_security_overview', 'get_security_checks', 'get_cis_benchmarks', 'trigger_deep_scan']


def __getattr__(name):
    return getattr(_impl, name)
