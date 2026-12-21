"""Forecast only recurring metered charges, keeping posted net spend intact."""

from calendar import monthrange
from decimal import Decimal
from statistics import median

from .analysis import DAY, total


def outlook(today, valid, usage):
    end = max(valid, default=None)
    if not end or not 1 <= (today - end).days <= 2:
        return None
    booked = total(valid, today.replace(day=1), end)
    dates = [end - DAY * i for i in reversed(range(28))]
    if booked is None or any(d not in valid or d not in usage for d in dates):
        return None

    amounts = [usage[d] for d in dates]
    previous = sum(amounts[-14:-7]) / 7
    recent = sum(amounts[-7:]) / 7
    rising = sum(a > b for a, b in zip(amounts[-7:], amounts[-14:-7]))
    history = []
    for i, day in enumerate(dates):
        base = sum(amounts[i - 7 : i]) / 7 if i >= 7 else None
        spike = base is not None and amounts[i] - base >= max(100, base * Decimal(".30"))
        history.append(dict(day=str(day), amount=amounts[i], spike=spike))

    remaining = monthrange(end.year, end.month)[1] - end.day
    estimates = []
    for i in range(1, remaining + 1):
        day = end + DAY * i
        value = median(usage[d] for d in dates if d.weekday() == day.weekday())
        estimates.append(dict(day=str(day), amount=value.quantize(Decimal(".01"))))
    return dict(
        through=str(end),
        booked=booked,
        history=history,
        estimates=estimates,
        forecast=booked + sum(p["amount"] for p in estimates),
        recent=recent,
        previous=previous,
        rising=rising,
        sustained=rising >= 5 and recent - previous >= max(50, previous * Decimal(".15")),
    )
