from datetime import date
from decimal import Decimal

from cloudlens.core.billing.analysis import DAY
from cloudlens.core.billing.usage_outlook import outlook


def sample():
    end = date(2026, 12, 17)
    usage = {end - i * DAY: Decimal(500) for i in range(28)}
    valid = usage.copy()
    valid[end - DAY] += 21000
    return end, valid, usage


def test_renewal_once_and_pending_day_estimated():
    end, valid, usage = sample()
    result = outlook(end + 2 * DAY, valid, usage)
    assert result["forecast"] == 31 * 500 + 21000
    assert result["estimates"][0]["day"] == "2026-12-18"
    assert not result["sustained"] and not any(d["spike"] for d in result["history"])


def test_weekday_median_and_independent_alerts():
    end, valid, usage = sample()
    for i in range(7):
        usage[end - DAY * i] += 100
    usage[end] += 500
    result = outlook(end + DAY, valid, usage)
    assert result["sustained"] and result["history"][-1]["spike"]
    assert result["estimates"][6]["amount"] == 500


def test_stale_missing_or_cross_month():
    end, valid, usage = sample()
    assert outlook(end + 3 * DAY, valid, usage) is None
    assert outlook(date(2027, 1, 1), {date(2026, 12, 31): Decimal(1)}, usage) is None
    del valid[end - DAY * 26]
    assert outlook(end + DAY, valid, usage) is None
