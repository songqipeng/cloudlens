"""Compatibility imports. New code uses web.backend.api.v1.tags."""
from web.backend.api.v1 import tags as _impl

router = _impl.router
TagRuleRequest = _impl.TagRuleRequest
VirtualTagRequest = _impl.VirtualTagRequest
TagPreviewRequest = _impl.TagPreviewRequest
list_virtual_tags = _impl.list_virtual_tags
get_virtual_tag = _impl.get_virtual_tag
create_virtual_tag = _impl.create_virtual_tag
update_virtual_tag = _impl.update_virtual_tag
delete_virtual_tag = _impl.delete_virtual_tag
preview_tag_matches = _impl.preview_tag_matches
get_tag_cost = _impl.get_tag_cost
clear_tag_cache = _impl.clear_tag_cache
__all__ = ['router', 'TagRuleRequest', 'VirtualTagRequest', 'TagPreviewRequest', 'list_virtual_tags', 'get_virtual_tag', 'create_virtual_tag', 'update_virtual_tag', 'delete_virtual_tag', 'preview_tag_matches', 'get_tag_cost', 'clear_tag_cache']


def __getattr__(name):
    return getattr(_impl, name)
