"""按账号和账期汇总税前净额，保留退款和零金额。"""

import logging
from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, Optional

from cloudlens.core.config import CloudAccount
from cloudlens.core.database import DatabaseFactory

logger = logging.getLogger(__name__)


def get_billing_overview_from_db(
    account_config: CloudAccount,
    billing_cycle: Optional[str] = None,
    *,
    db=None,
) -> Optional[Dict[str, Any]]:
    """
    从本地账单数据库读取成本概览（优先使用，速度快）

    Args:
        account_config: 账号配置对象
        billing_cycle: 账期，格式 YYYY-MM，默认当前月

    Returns:
        成本概览数据，如果数据库不存在或读取失败则返回 None
    """
    try:
        if billing_cycle is None:
            billing_cycle = datetime.now().strftime("%Y-%m")

        if db is None:
            db = DatabaseFactory.create_adapter("mysql")

        # 构造正确的 account_id 格式：{access_key_id[:10]}-{account_name}
        account_id = f"{account_config.access_key_id[:10]}-{account_config.name}"

        # 按产品聚合当月成本
        product_results = db.query(
            """
            SELECT
                product_name,
                product_code,
                subscription_type,
                SUM(pretax_amount) as total_pretax
            FROM bill_items
            WHERE account_id = %s
                AND billing_cycle = %s
                AND pretax_amount IS NOT NULL
            GROUP BY product_name, product_code, subscription_type
        """,
            (account_id, billing_cycle),
        )

        if not product_results:
            return None
        return summarize_products(product_results, billing_cycle, "local_db")
    except Exception as e:
        logger.error(f"从本地数据库读取账单概览失败: {str(e)}")
        return None


def summarize_products(product_results, billing_cycle: str, source: str) -> Dict[str, Any]:
    """Aggregate grouped database rows or normalized provider rows before rounding."""
    by_product: Dict[str, Decimal] = {}
    by_product_name: Dict[str, str] = {}
    by_product_subscription: Dict[str, Dict[str, Decimal]] = {}
    total = Decimal(0)

    for row in product_results:
        # 处理字典格式的结果（MySQL）
        if isinstance(row, dict):
            product_name = row.get("product_name") or "unknown"
            product_code = row.get("product_code") or "unknown"
            subscription_type = row.get("subscription_type") or "Unknown"
            pretax = Decimal(str(row.get("total_pretax") or 0))
        else:
            product_name = row[0] or "unknown"
            product_code = row[1] or "unknown"
            subscription_type = row[2] or "Unknown"
            pretax = Decimal(str(row[3] or 0))

        if not pretax.is_finite():
            raise ValueError("Non-finite billing amount")
        if product_code not in by_product_name:
            by_product_name[product_code] = product_name

        by_product[product_code] = by_product.get(product_code, Decimal(0)) + pretax
        by_product_subscription.setdefault(product_code, {})
        by_product_subscription[product_code][subscription_type] = (
            by_product_subscription[product_code].get(subscription_type, Decimal(0)) + pretax
        )

        total += pretax

    return {
        "billing_cycle": billing_cycle,
        "total_pretax": float(round(total, 2)),
        "by_product": {k: float(round(v, 2)) for k, v in by_product.items()},
        "by_product_name": by_product_name,
        "by_product_subscription": {
            code: {k: float(round(v, 2)) for k, v in sub.items()} for code, sub in by_product_subscription.items()
        },
        "data_source": source,
    }
