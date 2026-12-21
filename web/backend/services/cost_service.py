"""One cache and source selection policy for dashboard, billing and cost routes."""

from calendar import monthrange
from datetime import datetime, timedelta

from cloudlens.core.billing.overview import summarize_products
from cloudlens.core.cache import CacheManager
from cloudlens.runtime_config import billing_ttl
from web.backend.api.dependencies import get_account
from web.backend.repositories.bill_repository import BillRepository
from web.backend.services.base_service import BaseService


class CostService(BaseService):
    def __init__(self, repository=None, cache=None):
        super().__init__()
        self.bill_repository = repository or BillRepository()
        self.cache_manager = cache or CacheManager(ttl_seconds=billing_ttl())

    def get_billing_overview(self, account=None, billing_cycle=None, force_refresh=False):
        return self.totals(get_account(account), billing_cycle, force_refresh)

    def totals(self, config, billing_cycle=None, force_refresh=False):
        cycle = billing_cycle or datetime.now().strftime("%Y-%m")
        key = f"billing_net_v2_{cycle}"
        result = None
        if not force_refresh:
            cached = self.cache_manager.get(resource_type=key, account_name=config.name)
            if isinstance(cached, list) and cached and isinstance(cached[0], dict):
                if cached[0].get("billing_cycle") == cycle and "total_pretax" in cached[0]:
                    return cached[0]
            result = self.bill_repository.get_billing_overview(config, cycle)
        if result is None:
            items = self.bill_repository.get_provider_rows(config, cycle)
            rows = (
                (
                    item.get("ProductName"),
                    item.get("ProductCode") or item.get("PipCode"),
                    item.get("SubscriptionType"),
                    item.get("PretaxAmount"),
                )
                for item in items
            )
            result = summarize_products(rows, cycle, "bss_api")
            # Empty responses can precede bill publication. Do not cache them as a real zero bill.
            if not items:
                return result
        self.cache_manager.set(resource_type=key, account_name=config.name, data=[result])
        return result

    def comparable_cost(self, config, analyzer, start, days):
        """Use actual daily costs when available, otherwise prorate up to one full month."""
        length = monthrange(start.year, start.month)[1]
        elapsed = min(days, length)
        end = start.replace(day=elapsed)
        try:
            data = analyzer.get_real_cost_from_bills(
                account_name=config.name, start_date=start.date().isoformat(), end_date=end.date().isoformat()
            )
            if data and "error" not in data:
                amounts = (data.get("chart_data") or {}).get("costs")
                if amounts:
                    return float(sum(amounts))
                if data.get("total_cost") is not None:
                    return float(data["total_cost"])
        except Exception:
            self.logger.warning("日账单读取失败，使用月度净额估算", exc_info=True)
        totals = self.totals(config, start.strftime("%Y-%m"))
        return totals["total_pretax"] * elapsed / length

    def comparison(self, config, now, force_refresh=False):
        from cloudlens.core.cost_trend_analyzer import CostTrendAnalyzer

        cycle = now.strftime("%Y-%m")
        previous = (now.replace(day=1) - timedelta(days=1)).replace(day=1)
        year_ago = now.replace(year=now.year - 1, day=1)
        current = self.totals(config, cycle, force_refresh)["total_pretax"]
        analyzer = CostTrendAnalyzer()
        last = self.comparable_cost(config, analyzer, previous, now.day)
        try:
            annual = self.comparable_cost(config, analyzer, year_ago, now.day)
        except Exception:
            self.logger.warning("缺少去年同期账单", exc_info=True)
            annual = 0

        def change(base):
            return round((current - base) / base * 100, 2) if base > 0 else 0.0

        return {
            "current_month": round(current, 2),
            "last_month": round(last, 2),
            "yoy": change(annual),
            "mom": change(last),
            "current_cycle": cycle,
            "last_cycle": previous.strftime("%Y-%m"),
            "current_days": now.day,
            "comparable_days": min(now.day, monthrange(previous.year, previous.month)[1]),
        }

    @staticmethod
    def breakdown(totals):
        products = totals["by_product"]
        names = totals.get("by_product_name", {})
        subscriptions = totals.get("by_product_subscription", {})
        categories = [
            {
                "code": code,
                "name": names.get(code) or code,
                "amount": amount,
                "subscription": subscriptions.get(code, {}),
            }
            for code, amount in products.items()
            if amount != 0
        ]
        categories.sort(key=lambda row: row["amount"], reverse=True)
        return {
            "by_type": products,
            "total": totals["total_pretax"],
            "billing_cycle": totals["billing_cycle"],
            "source": "billing_overview",
            "categories": categories,
            "by_product_name": names,
        }

    def get_cost_breakdown(self, account=None, billing_cycle=None):
        data = self.breakdown(self.get_billing_overview(account, billing_cycle))
        return {**data, "breakdown": data["by_type"]}


def get_billing_overview_totals(account_config, billing_cycle=None, force_refresh=False):
    return CostService().totals(account_config, billing_cycle, force_refresh)
