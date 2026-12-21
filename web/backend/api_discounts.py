"""Compatibility imports. New code uses web.backend.api.v1.discounts."""
from web.backend.api.v1 import discounts as _impl

router = _impl.router
get_discounts_trend = _impl.get_discounts_trend
get_discounts_by_products = _impl.get_discounts_by_products
get_discounts_quarterly = _impl.get_discounts_quarterly
get_discounts_yearly = _impl.get_discounts_yearly
get_product_discount_trends = _impl.get_product_discount_trends
get_discounts_by_regions = _impl.get_discounts_by_regions
get_discounts_by_subscription_types = _impl.get_discounts_by_subscription_types
get_discount_optimization_suggestions = _impl.get_discount_optimization_suggestions
get_discount_anomalies = _impl.get_discount_anomalies
get_product_region_discount_matrix = _impl.get_product_region_discount_matrix
get_discounts_moving_average = _impl.get_discounts_moving_average
get_discounts_cumulative = _impl.get_discounts_cumulative
get_instance_lifecycle_discounts = _impl.get_instance_lifecycle_discounts
get_discount_insights = _impl.get_discount_insights
export_discounts = _impl.export_discounts
__all__ = ['router', 'get_discounts_trend', 'get_discounts_by_products', 'get_discounts_quarterly', 'get_discounts_yearly', 'get_product_discount_trends', 'get_discounts_by_regions', 'get_discounts_by_subscription_types', 'get_discount_optimization_suggestions', 'get_discount_anomalies', 'get_product_region_discount_matrix', 'get_discounts_moving_average', 'get_discounts_cumulative', 'get_instance_lifecycle_discounts', 'get_discount_insights', 'export_discounts']


def __getattr__(name):
    return getattr(_impl, name)
