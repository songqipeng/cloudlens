"""Compatibility imports. New code uses web.backend.api.v1.alerts."""
from web.backend.api.v1 import alerts as _impl

router = _impl.router
AlertRuleRequest = _impl.AlertRuleRequest
AlertRuleResponse = _impl.AlertRuleResponse
AlertResponse = _impl.AlertResponse
list_alert_rules = _impl.list_alert_rules
get_alert_rule = _impl.get_alert_rule
create_alert_rule = _impl.create_alert_rule
update_alert_rule = _impl.update_alert_rule
delete_alert_rule = _impl.delete_alert_rule
list_alerts = _impl.list_alerts
check_alert_rule = _impl.check_alert_rule
check_all_rules = _impl.check_all_rules
update_alert_status = _impl.update_alert_status
__all__ = ['router', 'AlertRuleRequest', 'AlertRuleResponse', 'AlertResponse', 'list_alert_rules', 'get_alert_rule', 'create_alert_rule', 'update_alert_rule', 'delete_alert_rule', 'list_alerts', 'check_alert_rule', 'check_all_rules', 'update_alert_status']


def __getattr__(name):
    return getattr(_impl, name)
