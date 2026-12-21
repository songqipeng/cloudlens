from datetime import date
from decimal import Decimal as D
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from web.backend import enterprise as api
from web.backend.services import decision_center as dc

DAY = date(2026, 12, 16)


def test_followup():
    c = dc.parse(dc.Question(question="最近半年 ECS 费用"), DAY)
    assert c.months == 6 and c.product == "ecs"
    nxt = dc.parse(dc.Question(question="这些实例折扣对吗", context=c), DAY)
    assert nxt.product == "ecs" and nxt.mode == "contract" and nxt.months == 6
    assert dc.parse(dc.Question(question="2026-11 预算"), DAY).day == date(2026, 11, 1)
    assert dc.parse(dc.Question(question="12月16日为什么涨了"), DAY).daily
    with pytest.raises(HTTPException):
        dc.parse(dc.Question(question="2月31日账单"), DAY)


def test_scope(monkeypatch):
    db = Mock()
    db.query_one.return_value = None
    monkeypatch.setattr(api, "database", lambda: db)
    with pytest.raises(HTTPException) as exc:
        api.decisions("other", dc.Question(question="账单"), dict(username="alex"))
    assert exc.value.status_code == 403
    with pytest.raises(ValueError):
        dc.Question(question="预算", context={"account": "other"})
    with pytest.raises(HTTPException) as exc:
        dc.answer((db, "tenant", DAY, {DAY: 1}, {}), None, dc.Question(question="合同"), False)
    assert exc.value.status_code == 403
    db.query.return_value = [dict(day=str(DAY)), dict(day="2026-12-15")]
    assert len(dc.bills((db, "tenant", DAY, {DAY: 1}, {}), DAY, DAY)) == 1
    assert db.query.call_args.args[1][0] == "tenant"


def test_decomposition():
    base = dict(
        item="PayAsYouGoBill", unit="GB", part="transfer", instance="i", spec="a", qty=10, gross=100, amount=D(80)
    )
    after = dict(base, qty=20, gross=240, amount=D(216))
    assert dc.decompose([base], [after]) == "用量 ¥80.00 · 原价单价 ¥32.00 · 有效折扣 ¥24.00"
    assert "规格变化" in dc.decompose([base], [dict(after, spec="b")])
    assert "无法拆分" in dc.decompose([base], [dict(after, qty=None)])
    assert "待核实" in dc.decompose([], [base])


def test_batch_replay():
    db = Mock()
    db.query.return_value = []
    orders = [
        dict(product="ecs", instance=i, amount="10", sub=i, parent="one", start="a", end="b", paid="time")
        for i in ("a", "b")
    ]
    db.query_one.return_value = dict(details=orders)
    rows = [
        dict(x, day=DAY, subscription="Subscription", item="SubscriptionOrder", part="", unit="", amount=D(10), id=1)
        for x in orders
    ]
    snap = (db, "key", DAY, {DAY: 20, date(2026, 12, 15): 0}, {})
    notes, _ = dc.diagnose(snap, dc.Context(day=DAY, daily=True), rows)
    assert "批量续订" in notes[1]
    db.query_one.return_value = None
    notes, _ = dc.diagnose(snap, dc.Context(day=DAY, daily=True), rows)
    assert "缺少唯一" in notes[1]


def test_scenario_backtest():
    c = dc.parse(dc.Question(question="目标降本15% 月增长2% 资源调整-500"), DAY)
    assert (c.target, c.growth, c.adjustment) == (15, 2, -500)
    history = [(date(2026, m, 1), {"active": D(100), "gone": D(50)}) for m in (8, 9, 10)]
    history.append((date(2026, 11, 1), {"active": D(100), "new": D(20)}))
    months, checks, error = dc.forecast(history, DAY, c)
    assert len(months) == 12 and months[0] == ("2027-01", D("3294.40"))
    assert error == 25 and checks[0]["历史预测"] == "¥4,500.00"
    with pytest.raises(HTTPException):
        dc.parse(dc.Question(question="目标降本110%"), DAY)


def test_exclusive():
    def task(i, v, step="assign"):
        return dict(id=str(v), instance=i, title=i, annual=D(v), executed=None, step=step)

    saved, rows = dc.portfolio(
        [task("x", 10), task("x", 11), task("y", 4), task("z", 90, "post"), task("", 200), task("a", 55, "reject")],
        D(20),
    )
    assert saved == 15 and sum(r["处理"] == "纳入评估" for r in rows) == 2


@pytest.mark.parametrize("state", ["pending", "confirmed", "excluded", "refunded"])
def test_evidence_state(monkeypatch, state):
    from web.backend.services import finance_report

    term = dict(code="vm", target="整单", duration="不限时长", payable="0.7")
    contract = dict(
        id="contract-a", effective_from="2026-01-01", effective_to="2026-12-31", rules=dict(price_terms=[term])
    )
    line = dict(
        day=str(DAY), product="ecs", code="vm", part="实例", instance="i-a", amount=D("90"), gross=D(100), bill_id=12
    )
    monkeypatch.setattr(finance_report, "contract_basis", lambda *args: ([contract], {}))
    monkeypatch.setattr(dc.ops, "pricing_lines", lambda *args: [line, dict(line, instance="i-b")])
    grouped = dc.ops.p.audit([line], [contract])[0]
    subject = dc.ops.discount_subject("2026-12", grouped)
    monkeypatch.setattr(dc.ops, "records", lambda *args: {subject: dict(payload=dict(state=state))})
    notes, sections = dc.contract_sections((None, "key"), None, dc.Context(day=DAY, instance="i-a"), ["2026-12"])
    assert len(sections[0]["rows"]) == 1
    row = sections[0]["rows"][0]
    assert row["条款"] == "C1.1" and row["账单行 ID"] == "12" and row["超价差额"] == "¥20.00"
    assert sections[1]["rows"][0]["合同或巡检版本"] == "contract-a"
    assert ("待复核差额 ¥20.00" in notes[0]) == (state == "pending")
    contract["rules"]["price_terms"].append(dict(term, payable="0.6"))
    notes, sections = dc.contract_sections((None, "key"), None, dc.Context(day=DAY), ["2026-12"])
    assert sections[0]["rows"][0]["状态"] == "范围待核"
    assert "待复核差额 ¥0.00" in notes[0]


def test_common_dates():
    days = [date(2026, 7, 1), date(2026, 7, 2), date(2026, 12, 1)]
    rows = [dict(day=d, amount=D(n), product="ecs") for d, n in zip(days, [2, 200, 5])]
    _, result = dc.product_trend(rows, days, days[0], days[-1])
    assert result["rows"][0]["入账变化"] == "¥3.00"
