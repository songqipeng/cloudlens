from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from cloudlens.core.services.renewal_history import add_note, basis, rules_from_pdf, switch


config = SimpleNamespace(provider="aliyun", name="demo", access_key_id="sample")


def test_rejects_mismatched_owner_and_missing_lines():
    db = Mock()
    db.query_one.return_value = {"owner_id": "account-a"}
    with patch("cloudlens.core.framework_contract.parse_framework_contract_pdf") as parse:
        parse.return_value = {"cloud_uid": "account-b"}
        with pytest.raises(ValueError, match="UID"):
            rules_from_pdf(db, config, b"pdf")
        parse.return_value = {"cloud_uid": "account-a", "rules": {}}
        with pytest.raises(ValueError, match="规格族"):
            rules_from_pdf(db, config, b"pdf")
    db.execute.assert_not_called()


def test_contract_versions_fail_closed_and_active_fallback_is_explicit():
    db = Mock()
    db.query_one.return_value = None
    with pytest.raises(ValueError):
        basis(db, "demo", [], "f" * 64)
    assert db.query_one.call_args.args[1] == ("demo", "f" * 64)
    active = [{"id": "one"}]
    assert basis(db, "demo", active, "active")[0] == active


def test_revert_preserves_versions_and_rejects_stale_selection():
    db = Mock()
    current = {"token": None, "snapshot": {"basis": {"version": "a" * 64}}}
    selection = {"payload": {"version": "a" * 64}}
    db.query_one.side_effect = [current, selection, current, selection]
    with pytest.raises(ValueError, match="已变化"):
        switch(db, config, "active", "b" * 64, "user")
    db.rollback.assert_called_once()
    db.execute.assert_not_called()
    switch(db, config, "active", "a" * 64, "user")
    db.commit.assert_called_once()
    writes = db.execute.call_args_list
    assert writes[0].args[1][1:3] == ("switch", "user")
    assert "completed=NULL" in writes[-1].args[0]
    assert not any("DELETE" in c.args[0] for c in writes)


def test_note_must_belong_to_the_original_run_and_alert():
    db = Mock()
    db.query_one.return_value = {"payload": {"alerts": [{"instance": "i", "kind": "review"}]}}
    for instance, kind, note in [("other", "review", "x"), ("i", "month", "x"), ("i", "review", " ")]:
        with pytest.raises(ValueError):
            add_note(db, "scope", 4, instance, kind, "resolved", note, "demo")
    db.execute.assert_not_called()
    add_note(db, "scope", 4, "i", "review", "investigating", "check", "demo")
    assert db.query_one.call_args.args[1] == ("scope", 4)
    assert db.execute.call_args.args[1][:3] == ("scope", "note", "demo")


def test_continuous_alert_keeps_latest_note_only_within_episode():
    from cloudlens.core.services.renewal_history import attach_handling, carry_alerts

    alert = dict(instance="i", kind="review", day="2026-12-07", items=["实例"], evidence={"amount": 500})
    first = dict(alerts=[alert], basis={"version": "v1"}, checked="first")
    current = dict(alerts=[dict(alert)], basis=first["basis"], checked="current")
    carry_alerts(current, 8, first)
    assert current["alerts"][0]["first_run"] == 8
    db = Mock()
    db.query_one.return_value = dict(id=12, payload=current)
    db.query.return_value = [
        dict(payload=dict(instance="i", kind="review", run=n, state=state, note="test"),
             actor="admin", recorded="2026-12-18")
        for n, state in [(6, "resolved"), (9, "reopened"), (8, "resolved")]
    ]
    attach_handling(db, "cf", current)
    assert current["run"] == 12
    assert current["alerts"][0]["handling"]["state"] == "reopened"
    assert db.query.call_args.args[1] == ("cf", 8)


@pytest.mark.parametrize("change", [
    dict(kind="week"), dict(items=["数据盘"]), dict(day="2026-12-17"),
    dict(expires="2027-03-20"), dict(evidence={"amount": 600}),
])
def test_changed_evidence_and_recurrence_reset_handling(change):
    from cloudlens.core.services.renewal_history import carry_alerts

    a = dict(instance="i", kind="month", day="2026-12-07", items=["实例"], expires="2027-01-08")
    prior = dict(alerts=[a], basis={"version": "v1"})
    report = dict(alerts=[dict(a, **change)], basis=prior["basis"])
    carry_alerts(report, 18, prior)
    assert "first_run" not in report["alerts"][0]
    report["alerts"] = [a.copy()]
    carry_alerts(report, 19, dict(prior, alerts=[]))
    carry_alerts(report, 20, dict(prior, basis={"version": "v2"}))
    assert "first_run" not in report["alerts"][0]
