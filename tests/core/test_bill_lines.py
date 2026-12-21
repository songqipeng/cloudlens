from decimal import Decimal
from unittest.mock import Mock

from cloudlens.core.bill_storage import BillStorageManager


def test_duplicate_daily_charges_retain_precision_and_repeatable_keys():
    storage = BillStorageManager()
    storage._db = Mock()
    item = {"InstanceID": "i-1", "BillingDate": "2026-09-23", "PretaxAmount": "1.12345678"}
    items = [item, dict(item, InstanceID="i-2"), item, dict(item, BillingDate="2026-09-24")]
    for _ in range(2):
        assert storage.insert_bill_items("test", "2026-09", items) == (4, 0)
        sql, rows = storage._db.executemany.call_args.args
        assert "line_no" in sql
        assert [row[-1] for row in rows] == [0, 0, 1, 0]
        assert all(row[12] == Decimal("1.12345678") for row in rows)
