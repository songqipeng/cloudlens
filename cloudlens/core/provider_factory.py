"""Shared provider construction. SDK imports stay local to the selected cloud."""
from typing import Optional

from cloudlens.core.config import CloudAccount
from cloudlens.core.provider import BaseProvider


def get_provider(account_config: CloudAccount, region: Optional[str] = None) -> BaseProvider:
    if account_config.provider == "aliyun":
        from cloudlens.providers.aliyun.provider import AliyunProvider as provider
    elif account_config.provider == "tencent":
        from cloudlens.providers.tencent.provider import TencentProvider as provider
    else:
        raise ValueError(f"不支持的云厂商: {account_config.provider}，当前支持 aliyun 和 tencent")
    return provider(
        account_config.name,
        account_config.access_key_id,
        account_config.access_key_secret,
        region or account_config.region,
    )
