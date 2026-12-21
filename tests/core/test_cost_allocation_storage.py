from datetime import datetime
from unittest.mock import patch

from cloudlens.core.cost_allocation import CostAllocationStorage


@patch("cloudlens.core.cost_allocation.DatabaseFactory.create_adapter")
def test_mysql_rules_before_results_and_account_filter(factory):
    db = factory.return_value
    storage = CostAllocationStorage(db_type="mysql")
    statements = [call.args[0] for call in db.execute.call_args_list]
    assert "CREATE TABLE IF NOT EXISTS allocation_rules" in statements[0]
    assert "CREATE TABLE IF NOT EXISTS allocation_results" in statements[1]

    now = datetime.now()
    db.query.return_value = [{"id": "1", "created_at": now}]
    results = storage.list_results(account_id="sample", limit=5)
    sql, params = db.query.call_args.args
    assert "SELECT id FROM allocation_rules WHERE account_id = %s" in sql
    assert params == ("sample", 5)
    assert results[0].created_at == now
    assert storage.list_rules(account_id="sample")[0].created_at == now
