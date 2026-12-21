"""Aliyun BSS transport for overview and resource-level costs."""

from typing import Any, Dict, List, Optional

from cloudlens.core.config import CloudAccount


def query_instance_bill(
    account_config: CloudAccount,
    billing_cycle: str,
    product_code: str,
    subscription_type: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    调用阿里云 BSS OpenAPI QueryInstanceBill，返回原始条目列表
    """
    if account_config.provider != "aliyun":
        raise ValueError("阿里云 BSS 仅支持阿里云账号")
    try:
        from aliyunsdkcore.client import AcsClient
        from aliyunsdkcore.request import CommonRequest
    except Exception as e:
        raise RuntimeError(f"阿里云 SDK 不可用：{e}")

    import json

    client = AcsClient(
        account_config.access_key_id,
        account_config.access_key_secret,
        "cn-hangzhou",
    )

    items: List[Dict[str, Any]] = []
    page_num = 1
    page_size = 100

    while True:
        request = CommonRequest()
        request.set_domain("business.aliyuncs.com")
        request.set_version("2017-12-14")
        request.set_action_name("QueryInstanceBill")
        request.set_method("POST")

        request.add_query_param("BillingCycle", billing_cycle)
        request.add_query_param("ProductCode", product_code)
        if subscription_type:
            request.add_query_param("SubscriptionType", subscription_type)
        request.add_query_param("PageNum", page_num)
        request.add_query_param("PageSize", page_size)

        resp = client.do_action_with_exception(request)
        data = json.loads(resp)

        # 兼容不同返回结构
        data_node = data.get("Data") or {}
        items_node = (data_node.get("Items") or {}).get("Item")
        if items_node is None:
            items_node = data_node.get("Item")
        if items_node is None:
            items_node = []
        if not isinstance(items_node, list):
            items_node = [items_node]

        items.extend([i for i in items_node if isinstance(i, dict)])

        total_count = int(data.get("TotalCount") or data_node.get("TotalCount") or 0)
        if total_count and len(items) >= total_count:
            break
        if len(items_node) < page_size:
            break
        page_num += 1

    return items


def query_bill_overview(account_config: CloudAccount, billing_cycle: str) -> List[Dict[str, Any]]:
    """
    调用阿里云 BSS OpenAPI QueryBillOverview，返回 Item 列表
    """
    if account_config.provider != "aliyun":
        raise ValueError("阿里云 BSS 仅支持阿里云账号")
    try:
        from aliyunsdkcore.client import AcsClient
        from aliyunsdkcore.request import CommonRequest
    except Exception as e:
        raise RuntimeError(f"阿里云 SDK 不可用：{e}")

    import json

    client = AcsClient(
        account_config.access_key_id,
        account_config.access_key_secret,
        "cn-hangzhou",
    )

    request = CommonRequest()
    request.set_domain("business.aliyuncs.com")
    request.set_version("2017-12-14")
    request.set_action_name("QueryBillOverview")
    request.set_method("POST")
    request.add_query_param("BillingCycle", billing_cycle)

    resp = client.do_action_with_exception(request)
    data = json.loads(resp)

    data_node = data.get("Data") or {}
    items_node = ((data_node.get("Items") or {}).get("Item")) or []
    if not isinstance(items_node, list):
        items_node = [items_node]
    return [i for i in items_node if isinstance(i, dict)]
