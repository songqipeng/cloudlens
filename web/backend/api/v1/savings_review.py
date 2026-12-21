"""Manual evidence for two comparable service periods, normalized at the old discount."""

from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, Field


class Evidence(BaseModel):
    before: Decimal = Field(gt=0, lt=10**12)
    after: Decimal = Field(ge=0, lt=10**12)
    volume: Decimal = Field(gt=0, lt=10**12)
    new_volume: Decimal = Field(gt=0, lt=10**12)
    paid: Decimal = Field(gt=0, le=100)
    new_paid: Decimal = Field(gt=0, le=100)
    p95: Decimal = Field(ge=0, lt=10**9)
    new_p95: Decimal = Field(ge=0, lt=10**9)
    limit: Decimal = Field(gt=0, lt=10**9)

    def result(self):
        def money(n):
            return n.quantize(Decimal(".01"), rounding=ROUND_HALF_UP)

        base = money(self.before * self.new_volume / self.volume)
        actual = money(self.after * self.paid / self.new_paid)
        return dict(
            baseline=base,
            actual=actual,
            usage=money(self.before) - base,
            discount=actual - money(self.after),
            net=base - actual,
            latency_change=self.new_p95 - self.p95,
            safe=self.new_p95 <= self.limit,
        )


from datetime import date
from typing import Literal

from fastapi import HTTPException


class Action(BaseModel):
    step: Literal["assign", "approve", "reject", "execute", "fail", "rollback", "post"]
    version: int = Field(ge=0)
    owner: str = Field(default="", max_length=128)
    note: str = Field(min_length=1, max_length=300)
    annual: Decimal | None = Field(default=None, ge=0, lt=10**12, decimal_places=2)
    executed: date | None = None
    month: str = ""
    evidence: Evidence | None = None


def transition(history, action, user, now):
    previous = history[-1]["step"] if history else ""
    allowed = {
        "": ["assign"],
        "assign": ["approve", "reject"],
        "reject": ["assign"],
        "approve": ["execute", "fail"],
        "execute": ["rollback", "post", "fail"],
        "fail": ["rollback"],
        "rollback": ["assign"],
    }
    if action.version != len(history) or action.step not in allowed.get(previous, []):
        raise HTTPException(409, "状态已变化或操作顺序错误")
    actor = user.get("username")
    if not actor or not action.note.strip():
        raise HTTPException(422, "需要处理人和依据")
    owner = action.owner.strip() if action.step == "assign" else history[-1]["owner"]
    if not owner or (action.step == "assign" and action.annual is None):
        raise HTTPException(422, "需要负责人及预计年省")
    if action.step in ("approve", "reject"):
        if user.get("role") != "admin" or actor in (owner, history[-1]["actor"]):
            raise HTTPException(403, "需要独立管理员审批")
    elif action.step != "assign" and owner != actor:
        raise HTTPException(403, "仅限负责人处理")
    if action.step == "execute" and (not action.executed or not date(2000, 1, 1) <= action.executed <= now):
        raise HTTPException(422, "核对执行日期")
    if action.step == "post":
        if (
            not action.evidence
            or action.month >= now.strftime("%Y-%m")
            or action.month <= str(history[-1]["executed"])[:7]
        ):
            raise HTTPException(422, "选择执行月之后的完整月份")
        result = action.evidence.result()
        if not result["safe"] or result["net"] <= 0:
            raise HTTPException(422, "性能或净收益未达标")
    return owner
