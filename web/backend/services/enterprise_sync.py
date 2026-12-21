"""Compare a full monthly source snapshot without changing authoritative books."""

import json
from decimal import Decimal
from hashlib import sha256
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    key: str = Field(min_length=1, max_length=255)
    amount: Decimal | None = Field(default=None, max_digits=30, decimal_places=12)


class Batch(BaseModel):
    kind: Literal["erp", "invoice", "cmdb"]
    period: str = Field(pattern=r"^20[0-9]{2}-(0[1-9]|1[0-2])$")
    provider: Literal["aws", "azure", "aliyun"] = "aliyun"
    currency: str = Field(pattern=r"^[A-Z]{3}$", default="CNY")
    rows: list[Record] = Field(max_length=5000)


def compare(batch, local):
    external = {}
    for row in batch.rows:
        if row.key in external or (batch.kind == "cmdb") != (row.amount is None):
            raise HTTPException(422, "键重复或金额字段不适用")
        external[row.key] = row.amount
    diffs = []
    for k in sorted(set(external) | set(local)):
        state = (
            "仅外部"
            if k not in local
            else "仅本地"
            if k not in external
            else "金额不同"
            if external[k] != local[k]
            else None
        )
        if state:
            diffs.append(dict(key=k, state=state, local=local.get(k), external=external.get(k)))
    return dict(local=len(local), external=len(external), differences=diffs)


def reconcile(db, org, actor, batch, local):
    from cloudlens.core.enterprise import event, transaction

    result = compare(batch, local)
    body = batch.model_dump(exclude={"rows"})
    canonical = [body, sorted(local.items()), sorted((x.key, x.amount) for x in batch.rows)]
    digest = sha256(
        json.dumps(
            canonical,
            default=lambda n: format(n, "f").rstrip("0").rstrip(".") if n.as_tuple().exponent < 0 else str(n),
            sort_keys=True,
        ).encode()
    ).hexdigest()
    with transaction(db):
        row = db.execute(
            """INSERT IGNORE INTO ent_recon(org,digest,kind,period,actor,report)
            VALUES(%s,%s,%s,%s,%s,%s)""",
            (
                org,
                digest,
                batch.kind,
                batch.period,
                actor,
                json.dumps({**body, **result}, default=str, ensure_ascii=False),
            ),
        )
        if row.rowcount:
            event(
                db,
                org,
                actor,
                "integration.reconciled",
                f"{batch.kind} {batch.period} 差异 {len(result['differences'])} · {digest}",
            )
    return dict(**result, digest=digest, repeated=not row.rowcount)
