from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from cloudlens.core.services.renewal_watch import TZ, run_account, status, summarize, watch_key


NOW = datetime(2026, 12, 18, 10, tzinfo=TZ)
CONFIG = SimpleNamespace(name="demo", provider="aliyun", access_key_id="test")


@pytest.mark.parametrize("days,kind", [
    (None, "unknown_expiry"), (-1, "expired"), (0, "today"), (1, "one"), (2, "week"),
    (7, "week"), (8, "month"), (30, "month"), (31, None),
])
def test_expiry_alerts_are_exclusive_and_deduplicated(days, kind):
    row = dict(instance_id="a", days=days, check="within")
    alerts = summarize([row, row], NOW)["alerts"]
    assert [a["kind"] for a in alerts] == ([kind] if kind else [])


def test_full_price_not_confused_with_confirmed_contract_difference():
    item = dict(item="实例", gross=100, amount=100, check="no_terms")
    rows = [
        dict(instance_id="a", days=31, check="partial", parts=[item]),
        dict(instance_id="b", days=31, check="review", parts=[dict(item, check="review")]),
        dict(instance_id="c", days=31, check="mismatch"),
    ]
    report = summarize(rows, NOW)
    assert report["matched"] == 2 and report["gaps"] == 1
    assert [a["kind"] for a in report["alerts"]] == ["full_price", "review", "mismatch"]


def test_scope_isolation_and_no_claim_no_cloud_calls():
    db = Mock()
    assert watch_key(CONFIG) != watch_key(SimpleNamespace(**(vars(CONFIG) | {"name": "another"})))
    db.execute.return_value.rowcount = 0
    with patch("cloudlens.core.services.renewal_watch.inspect_account") as inspect:
        run_account(db, CONFIG, NOW)
        inspect.assert_not_called()
    db.query_one.return_value = {"enabled": 0, "snapshot": {"checked": NOW.isoformat()}}
    assert status(db, CONFIG, NOW) == {"state": "disabled"}


def test_failed_cloud_read_schedules_retry_and_preserves_snapshot_on_exception():
    db = Mock()
    db.execute.return_value.rowcount = 1
    with patch("cloudlens.core.services.renewal_watch.inspect_account") as inspect:
        inspect.return_value = {"alerts": [{"kind": "unavailable"}]}
        run_account(db, CONFIG, NOW)
        args = db.execute.call_args.args[1]
        assert args[1] is None and args[2] == "Incomplete"
        inspect.side_effect = RuntimeError()
        with pytest.raises(RuntimeError):
            run_account(db, CONFIG, NOW)
        assert "snapshot" not in db.execute.call_args.args[0]
