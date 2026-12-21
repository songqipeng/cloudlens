"""CLI 账号选择与兼容导出。"""
from cloudlens.core.provider_factory import get_provider as get_provider


def smart_resolve_account(cm, ctx_mgr, account_name=None):
    """智能解析账号名称"""
    if account_name:
        account = cm.get_account(account_name)
        if account:
            ctx_mgr.set_last_account(account_name)
            return account
        else:
            raise ValueError(f"账号 '{account_name}' 不存在")

    # 尝试从上下文获取
    current = ctx_mgr.get_last_account()
    if current:
        return cm.get_account(current)

    # 获取第一个账号
    accounts = cm.list_accounts()
    if accounts:
        return accounts[0]

    raise ValueError("未找到可用账号，请先使用 'cl config add' 添加账号")
