"""Account-scoped renewal rules and append-only inspection records."""

import json
from datetime import datetime
from hashlib import sha256

from cloudlens.core.bill_sync import TZ


def ensure_history(db):
    db.execute("""CREATE TABLE IF NOT EXISTS ecs_watch_versions (
        scope_id CHAR(64), version_id CHAR(64), filename VARCHAR(255) NOT NULL,
        terms JSON NOT NULL, PRIMARY KEY(scope_id,version_id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS ecs_watch_history (
        id BIGINT AUTO_INCREMENT PRIMARY KEY, scope_id CHAR(64) NOT NULL,
        kind VARCHAR(20) NOT NULL, actor VARCHAR(128) NOT NULL, payload JSON NOT NULL,
        recorded DATETIME NOT NULL, INDEX watch_events(scope_id,kind,id))""")


def unpack(value):
    return json.loads(value) if isinstance(value, str) else value


def record(db, scope, kind, payload, actor="scheduler"):
    db.execute("""INSERT INTO ecs_watch_history(scope_id,kind,actor,payload,recorded)
        VALUES (%s,%s,%s,%s,%s)""", (scope, kind, actor, json.dumps(payload, ensure_ascii=False),
                                    datetime.now(TZ).replace(tzinfo=None)))


def rules_from_pdf(db, config, raw):
    from cloudlens.core.framework_contract import parse_framework_contract_pdf

    parsed = parse_framework_contract_pdf(raw)
    owner = db.query_one("""SELECT JSON_UNQUOTE(JSON_EXTRACT(raw_data,'$.OwnerID')) owner_id
        FROM bill_items WHERE account_id=%s AND product_code='ecs'
        AND JSON_EXTRACT(raw_data,'$.OwnerID') IS NOT NULL ORDER BY billing_date DESC, id DESC LIMIT 1""",
        (f"{config.access_key_id[:10]}-{config.name}",))
    if not parsed.get("cloud_uid") or not owner or str(owner["owner_id"]) != str(parsed["cloud_uid"]):
        raise ValueError("合同 UID 与当前账号的 ECS 账单不匹配或无法确认")
    terms = parsed["rules"].get("price_terms", [])
    if not any(t["code"] == "vm" and t["target"] == "实例" and t.get("families") for t in terms):
        raise ValueError("未识别到 ECS 规格族分项折扣")
    start = parsed.get("effective_from")
    end = parsed.get("effective_to")
    pricing = parsed["rules"].get("pricing_from")
    if not start or not end or not max(start, pricing or "") <= str(datetime.now(TZ).date()) <= end:
        raise ValueError("无法确认当前日期在合同价格有效期内")
    return {"effective_from": start, "effective_to": end, "parser_version": parsed["parser_version"],
            "rules": {"price_terms": terms, "pricing_from": pricing}}


def selected(db, scope):
    row = db.query_one("""SELECT payload FROM ecs_watch_history WHERE scope_id=%s AND kind='switch'
        ORDER BY id DESC LIMIT 1""", (scope,))
    return unpack(row["payload"])["version"] if row else "active"


def basis(db, scope, active, version=None):
    version = version or selected(db, scope)
    if version == "active":
        return active, {"version": version, "ids": [c["id"] for c in active]}
    found = db.query_one("""SELECT filename,terms FROM ecs_watch_versions
        WHERE scope_id=%s AND version_id=%s""", (scope, version))
    if not found:
        raise ValueError("当前账号没有该巡检版本")
    parsed = unpack(found["terms"])
    return [parsed], {"version": version, "filename": found["filename"],
                      "start": max(parsed["effective_from"], parsed["rules"].get("pricing_from") or ""),
                      "end": parsed["effective_to"]}


def history(db, scope):
    records = db.query("""SELECT id,kind,actor,payload,recorded FROM ecs_watch_history
        WHERE scope_id=%s ORDER BY id DESC LIMIT 100""", (scope,))
    for row in records:
        row["payload"] = unpack(row["payload"])
    versions = db.query("""SELECT version_id,filename FROM ecs_watch_versions
        WHERE scope_id=%s ORDER BY filename,version_id""", (scope,))
    return {"events": records, "versions": versions, "selected": selected(db, scope)}


def switch(db, config, version, expected, actor, raw=None, filename=None):
    from cloudlens.core.enterprise import transaction
    from cloudlens.core.services.renewal_watch import watch_key

    scope = watch_key(config)
    terms = None
    if raw:
        terms = rules_from_pdf(db, config, raw)
        version = sha256(raw).hexdigest()
    with transaction(db):
        current = db.query_one("""SELECT token,lease_until,snapshot FROM ecs_renewal_watch
            WHERE scope_id=%s FOR UPDATE""", (scope,))
        if not current or (current["token"] and current["lease_until"] > datetime.now(TZ).replace(tzinfo=None)):
            raise ValueError("未开启巡检或任务正在执行，请稍后刷新")
        previous = selected(db, scope)
        if previous != expected:
            raise ValueError("巡检版本已变化，请刷新")
        if version == previous:
            return
        if terms:
            db.execute("""INSERT IGNORE INTO ecs_watch_versions(scope_id,version_id,filename,terms)
                VALUES (%s,%s,%s,%s)""", (scope, version, filename[:255], json.dumps(terms)))
        contracts, meta = basis(db, scope, [], version)
        if contracts and not meta["start"] <= str(datetime.now(TZ).date()) <= meta["end"]:
            raise ValueError("巡检版本已过期或尚未生效")
        old = unpack(current["snapshot"])
        if old and not old.get("basis"):
            record(db, scope, "baseline", {**old, "basis": {"version": "active"}})
        record(db, scope, "switch", {**meta, "previous": previous}, actor)
        db.execute("""UPDATE ecs_renewal_watch SET snapshot=NULL,completed=NULL,lease_until=NULL,
            token=NULL,failure=NULL WHERE scope_id=%s""", (scope,))


def add_note(db, scope, run_id, instance, kind, state, note, actor):
    row = db.query_one("""SELECT payload FROM ecs_watch_history WHERE scope_id=%s
        AND id=%s AND kind IN ('run','baseline')""", (scope, run_id))
    if not row or not any(a["instance"] == instance and a["kind"] == kind
                          for a in unpack(row["payload"]).get("alerts", [])):
        raise ValueError("未找到该次巡检的提醒")
    if state not in ("investigating", "resolved", "reopened") or not note.strip():
        raise ValueError("请填写处理状态和说明")
    record(db, scope, "note", dict(run=run_id, instance=instance, kind=kind,
                                    state=state, note=note.strip()), actor)


def last_report(db, scope):
    row = db.query_one("""SELECT id,payload FROM ecs_watch_history
        WHERE scope_id=%s AND kind='run' ORDER BY id DESC LIMIT 1""", (scope,))
    if row:
        return row["id"], unpack(row["payload"])
    return None, {}


def carry_alerts(report, previous_id, previous):
    """Continue an issue only while evidence and contract basis are unchanged."""
    if not previous_id or previous.get("basis") != report.get("basis"):
        return
    old = {(a["instance"], a["kind"]): a for a in previous["alerts"]}
    for alert in report["alerts"]:
        prior = old.get((alert["instance"], alert["kind"]))
        if prior and all(prior.get(k) == alert.get(k) for k in ("day", "expires", "items", "evidence")):
            alert["first_run"] = prior.get("first_run", previous_id)


def attach_handling(db, scope, snapshot):
    if not snapshot.get("alerts"):
        return
    run, latest = last_report(db, scope)
    if not run or latest.get("checked") != snapshot["checked"]:
        return
    snapshot["run"] = run
    alerts = {(a["instance"], a["kind"]): a for a in snapshot["alerts"]}
    earliest = min(a.get("first_run", run) for a in alerts.values())
    notes = db.query("""SELECT payload,actor,recorded FROM ecs_watch_history
        WHERE scope_id=%s AND kind='note' AND id>%s ORDER BY id DESC""", (scope, earliest))
    for entry in notes:
        p = unpack(entry["payload"])
        a = alerts.get((p["instance"], p["kind"]))
        if a and "handling" not in a and a.get("first_run", run) <= p["run"] <= run:
            a["handling"] = dict(state=p["state"], note=p["note"], actor=entry["actor"],
                                 recorded=str(entry["recorded"]))
