"""Read billing data with the same account and amount rules as the CLI."""

from cloudlens.core.billing.overview import get_billing_overview_from_db
from cloudlens.core.database import DatabaseFactory
from cloudlens.providers.aliyun.billing import query_bill_overview
from web.backend.repositories.base_repository import BaseRepository


class BillRepository(BaseRepository):
    def __init__(self, db=None):
        super().__init__()
        self.db = db

    def get_billing_overview(self, account_config, billing_cycle=None):
        return get_billing_overview_from_db(account_config, billing_cycle, db=self.db)

    def get_provider_rows(self, account_config, billing_cycle):
        return query_bill_overview(account_config, billing_cycle)

    def monthly_totals(self, config):
        db = self.db if self.db is not None else DatabaseFactory.create_adapter("mysql")
        return db.query(
            """SELECT billing_cycle, SUM(pretax_amount) AS monthly_cost
               FROM bill_items
               WHERE account_id = %s AND billing_cycle IS NOT NULL
                 AND billing_cycle != '' AND pretax_amount IS NOT NULL
               GROUP BY billing_cycle ORDER BY billing_cycle ASC""",
            (f"{config.access_key_id[:10]}-{config.name}",),
        )
