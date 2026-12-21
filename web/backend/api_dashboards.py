"""Compatibility imports. New code uses web.backend.api.v1.dashboards."""
from web.backend.api.v1 import dashboards as _impl

router = _impl.router
WidgetConfigRequest = _impl.WidgetConfigRequest
DashboardRequest = _impl.DashboardRequest
get_dashboard_storage = _impl.get_dashboard_storage
list_dashboards = _impl.list_dashboards
get_dashboard_detail = _impl.get_dashboard_detail
create_dashboard = _impl.create_dashboard
update_dashboard = _impl.update_dashboard
delete_dashboard = _impl.delete_dashboard
get_summary = _impl.get_summary
get_dashboard_trend = _impl.get_dashboard_trend
get_dashboard_idle = _impl.get_dashboard_idle
__all__ = ['router', 'WidgetConfigRequest', 'DashboardRequest', 'get_dashboard_storage', 'list_dashboards', 'get_dashboard_detail', 'create_dashboard', 'update_dashboard', 'delete_dashboard', 'get_summary', 'get_dashboard_trend', 'get_dashboard_idle']


def __getattr__(name):
    return getattr(_impl, name)
