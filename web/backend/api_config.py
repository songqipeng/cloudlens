"""Compatibility imports. New code uses web.backend.api.v1.accounts."""
from web.backend.api.v1 import accounts as _impl

router = _impl.router
list_accounts = _impl.list_accounts
list_accounts_settings = _impl.list_accounts_settings
add_account = _impl.add_account
update_account = _impl.update_account
delete_account = _impl.delete_account
get_rules = _impl.get_rules
set_rules = _impl.set_rules
get_notification_config = _impl.get_notification_config
set_notification_config = _impl.set_notification_config
trigger_analysis = _impl.trigger_analysis
get_analysis_progress = _impl.get_analysis_progress
__all__ = ['router', 'list_accounts', 'list_accounts_settings', 'add_account', 'update_account', 'delete_account', 'get_rules', 'set_rules', 'get_notification_config', 'set_notification_config', 'trigger_analysis', 'get_analysis_progress']


def __getattr__(name):
    return getattr(_impl, name)


def _get_smtp_config_by_email(email):
    return _impl.account_service._get_smtp_config_by_email(email)
