"""Apply the most specific account rule to each verified bill line."""

import json
from decimal import Decimal

FIELDS = ("instance_id", "resource_group", "cost_unit", "product_name")


def read_rules(db, scope):
    db.execute("""CREATE TABLE IF NOT EXISTS billing_ownership (
        id CHAR(32) PRIMARY KEY, scope VARCHAR(100) NOT NULL,
        field_name VARCHAR(32) NOT NULL, source_value VARCHAR(255) NOT NULL,
        targets JSON NOT NULL, UNIQUE KEY matcher(scope,field_name,source_value)
    ) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin""")
    rows = db.query(
        "SELECT id,field_name,source_value,targets FROM billing_ownership WHERE scope=%s ORDER BY field_name,source_value",
        (scope,),
    )
    for row in rows:
        row["targets"] = json.loads(row["targets"])
    return rows


def weights(row, dimension, rules):
    if dimension not in ("project", "department"):
        return [(row.get(dimension) or "—", 1)]
    for field in FIELDS:
        targets = rules.get((field, row.get(field)))
        if targets:
            return [(t[dimension], Decimal(t["percent"]) / 100) for t in targets]
    return [("未分配", 1)]


def ensure_history(db):
    db.execute("""CREATE TABLE IF NOT EXISTS ownership_history(
        version BIGINT AUTO_INCREMENT PRIMARY KEY,scope VARCHAR(100) NOT NULL,
        actor VARCHAR(128),action VARCHAR(12),rule_data JSON NOT NULL,
        recorded TIMESTAMP DEFAULT CURRENT_TIMESTAMP,INDEX(scope,version)
    ) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin""")


def log_change(db, scope, actor, action, rule):
    db.execute(
        "INSERT INTO ownership_history(scope,actor,action,rule_data) VALUES (%s,%s,%s,%s)",
        (scope, actor, action, json.dumps(rule, ensure_ascii=False)),
    )


def changes(db, scope):
    ensure_history(db)
    rows = db.query(
        "SELECT version,actor,action,rule_data,recorded FROM ownership_history WHERE scope=%s ORDER BY version DESC LIMIT 100",
        (scope,),
    )
    for r in rows:
        if isinstance(r["rule_data"], str):
            r["rule_data"] = json.loads(r["rule_data"])
    return rows
