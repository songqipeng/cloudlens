"""Compatibility imports. New code uses web.backend.api.v1.cost_allocation."""
from web.backend.api.v1 import cost_allocation as _impl

router = _impl.router
AllocationRuleRequest = _impl.AllocationRuleRequest
list_allocation_rules = _impl.list_allocation_rules
get_allocation_rule = _impl.get_allocation_rule
create_allocation_rule = _impl.create_allocation_rule
update_allocation_rule = _impl.update_allocation_rule
delete_allocation_rule = _impl.delete_allocation_rule
execute_allocation = _impl.execute_allocation
list_allocation_results = _impl.list_allocation_results
get_allocation_result = _impl.get_allocation_result
__all__ = ['router', 'AllocationRuleRequest', 'list_allocation_rules', 'get_allocation_rule', 'create_allocation_rule', 'update_allocation_rule', 'delete_allocation_rule', 'execute_allocation', 'list_allocation_results', 'get_allocation_result']


def __getattr__(name):
    return getattr(_impl, name)
