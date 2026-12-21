"""Opt-in export readers and transactional event delivery cursors."""

import json
import logging
import os
import smtplib
import ssl
from datetime import datetime
from email.message import EmailMessage
from urllib.parse import urlsplit

import requests

from cloudlens.core.bill_sync import TZ
from cloudlens.core.enterprise import database, event, normalize, transaction


def settings(org):
    try:
        cfg = json.loads(os.getenv("CLOUDLENS_INTEGRATIONS") or "{}").get(org, {})
    except (ValueError, AttributeError):
        return {"invalid": True}
    if not isinstance(cfg, dict):
        return {"invalid": True}
    result = {"enabled": cfg.get("enabled") is True, "invalid": not isinstance(cfg.get("enabled", False), bool)}
    for group, allowed in (
        ("exports", ("aws", "azure")),
        ("channels", ("wecom", "dingtalk", "feishu", "email", "webhook")),
    ):
        values = cfg.get(group, {})
        if not isinstance(values, dict):
            result["invalid"] = True
            values = {}
        result[group] = {k: v for k, v in values.items() if k in allowed}
        if len(values) != len(result[group]):
            result["invalid"] = True
    if isinstance(cfg.get("test_channels"), dict):
        result["test_channels"] = {
            k: v for k, v in cfg["test_channels"].items() if k in ("wecom", "dingtalk", "feishu")
        }
    if isinstance(cfg.get("connectors"), dict):
        result["connectors"] = cfg["connectors"]
    if "ecs_review" in cfg:
        result["ecs_review"] = cfg["ecs_review"]
    return result


def https(url):
    if not isinstance(url, str) or any(c.isspace() for c in url):
        raise ValueError("Invalid URL")
    u = urlsplit(url)
    _ = u.port
    if u.scheme != "https" or not u.hostname or u.username or u.password or u.fragment:
        raise ValueError("HTTPS endpoint required")
    return u.hostname


def export_host(provider, url):
    host = https(url)
    if not (
        provider == "aws"
        and host.endswith(".amazonaws.com")
        and any(s == "s3" or s.startswith("s3-") for s in host.split("."))
        or provider == "azure"
        and host.endswith(".blob.core.windows.net")
    ):
        raise ValueError("Unexpected export host")
    return host


def fetch(provider, url):
    export_host(provider, url)
    with requests.get(url, stream=True, timeout=(5, 30), allow_redirects=False) as response:
        if response.status_code != 200:
            raise ValueError("Export unavailable")
        data = bytearray()
        for chunk in response.iter_content(65536):
            data.extend(chunk)
            if len(data) > 3_000_000:
                raise ValueError("Export too large")
    if data.startswith(b"\x1f\x8b"):
        import gzip
        import io

        with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
            data = stream.read(3_000_001)
            if len(data) > 3_000_000:
                raise ValueError("Expanded export too large")
    return data.decode("utf-8-sig")


def store_rows(db, org, actor, provider, rows):
    with transaction(db):
        db.executemany(
            """INSERT INTO ent_charge VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON DUPLICATE KEY UPDATE day=VALUES(day),product=VALUES(product),region=VALUES(region),
            resource=VALUES(resource),amount=VALUES(amount),currency=VALUES(currency)""",
            rows,
        )
        event(db, org, actor, "bill.import", f"{provider} · {len(rows)} 行")


def pull(db, org, provider, actor):
    url = settings(org).get("exports", {}).get(provider)
    if not url:
        raise ValueError("Missing source")
    rows = normalize(org, provider, fetch(provider, url), datetime.now(TZ).date())
    store_rows(db, org, actor, provider, rows)
    return len(rows)


def message_payload(channel, row):
    text = f"CloudLens #{row['id']} {row['action']} {row['detail']}"
    if channel == "email":
        return text
    return {
        "wecom": {"msgtype": "text", "text": {"content": text}},
        "dingtalk": {"msgtype": "text", "text": {"content": text}},
        "feishu": {"msg_type": "text", "content": {"text": text}},
        "webhook": dict(id=row["id"], action=row["action"], detail=row["detail"], org=row["org"]),
    }[channel]


def diagnostics(cfg):
    """Return fixed, public labels only. Never probe an endpoint or return its address."""
    result = []
    if cfg.get("invalid"):
        result.append(dict(name="服务端配置", status="配置格式或字段有误"))
    for name in ("aws", "azure", "wecom", "dingtalk", "feishu", "email", "webhook"):
        source = name in ("aws", "azure")
        entries = cfg.get("exports" if source else "channels", {})
        status = "未配置"
        if name in entries:
            dest = entries[name]
            try:
                if source:
                    export_host(name, dest)
                elif name == "email":
                    if not isinstance(dest, dict) or not all(
                        isinstance(dest.get(k), str) and dest[k].strip()
                        for k in ("host", "from", "to", "user", "password")
                    ):
                        raise ValueError
                    port = dest.get("port", 465)
                    if type(port) != int or not 0 < port < 65536:
                        raise ValueError
                else:
                    robot_config(name, dest)
                status = "已配置" if source or cfg.get("enabled") is True else "外发已关闭"
            except (ValueError, TypeError, AttributeError):
                status = "配置格式有误"
        result.append(dict(name=name, status=status))
    return result


def robot_config(channel, dest):
    if isinstance(dest, dict):
        secret = dest.get("secret")
        if channel not in ("feishu", "dingtalk") or not isinstance(secret, str) or not secret.strip():
            raise ValueError("Invalid signing configuration")
        url = dest.get("url")
    else:
        url, secret = dest, None
    https(url)
    return url, secret


def send(channel, dest, row):
    if channel == "email":
        msg = EmailMessage()
        msg["From"] = dest["from"]
        msg["To"] = dest["to"]
        msg["Subject"] = "CloudLens · " + row["action"]
        msg.set_content(message_payload(channel, row))
        with smtplib.SMTP_SSL(
            dest["host"], dest.get("port", 465), context=ssl.create_default_context(), timeout=10
        ) as client:
            client.login(dest["user"], dest["password"])
            client.send_message(msg)
        return
    dest, secret = robot_config(channel, dest)
    body = message_payload(channel, row)
    if secret:
        import base64
        import hashlib
        import hmac
        import time
        from urllib.parse import urlencode

        stamp = str(int(time.time() * (1000 if channel == "dingtalk" else 1)))
        material = (stamp + "\n" + secret).encode()
        key, msg = (secret.encode(), material) if channel == "dingtalk" else (material, b"")
        sign = base64.b64encode(hmac.new(key, msg, hashlib.sha256).digest()).decode()
        auth = dict(timestamp=stamp, sign=sign)
        if channel == "dingtalk":
            dest += ("&" if "?" in dest else "?") + urlencode(auth)
        else:
            body.update(auth)
    response = requests.post(
        dest,
        json=body,
        headers={"Idempotency-Key": f"{row['org']}-{row['id']}"} if channel == "webhook" else {},
        timeout=(3, 10),
        allow_redirects=False,
    )
    if not 200 <= response.status_code < 300:
        raise ValueError("Dispatch failed")
    if channel != "webhook":
        data = response.json()
        if data.get("errcode", data.get("code", data.get("StatusCode"))) != 0:
            raise ValueError("Robot rejected event")


def escalate(db, now):
    for row in db.query("""SELECT org,id FROM ent_work WHERE due<%s AND raised=0""", (now,)):
        with transaction(db):
            args = (row["org"], row["id"])
            case = db.query_one("SELECT state FROM ent_case WHERE org=%s AND id=%s FOR UPDATE", args)
            if not case or case["state"] not in ("pending", "approved"):
                continue
            work = db.query_one(
                "SELECT owner FROM ent_work WHERE org=%s AND id=%s AND raised=0 AND due<%s FOR UPDATE", args + (now,)
            )
            if work:
                db.execute("UPDATE ent_work SET raised=1 WHERE org=%s AND id=%s", args)
                event(
                    db,
                    args[0],
                    "system",
                    "case.overdue",
                    args[1] + " · " + work["owner"] + " · 已逾期，请组织管理员跟进",
                )


def init_cursor(db, org, channel):
    # First activation starts at the current event, excluding historical data.
    db.execute(
        """INSERT IGNORE INTO ent_cursor SELECT %s,%s,COALESCE(MAX(id),0)
                  FROM ent_event WHERE org=%s""",
        (org, channel, org),
    )


def deliver(db, org, channel, dest):
    init_cursor(db, org, channel)
    for _ in range(20):
        with transaction(db):
            cursor = db.query_one(
                "SELECT last_id FROM ent_cursor WHERE org=%s AND channel=%s FOR UPDATE", (org, channel)
            )
            row = db.query_one(
                """SELECT org,id,action,detail FROM ent_event WHERE org=%s AND id>%s AND
             (LEFT(action,5)='case.' OR LEFT(action,7)='notice.' OR action='rule.submit') ORDER BY id LIMIT 1""",
                (org, cursor["last_id"]),
            )
            if not row:
                return
            send(channel, dest, row)
            db.execute("UPDATE ent_cursor SET last_id=%s WHERE org=%s AND channel=%s", (row["id"], org, channel))


def tick():
    db = database()
    now = datetime.now(TZ)
    tenants = db.query("SELECT id,account FROM ent_org")
    for tenant in tenants:
        cfg = settings(tenant["id"])
        if cfg.get("enabled") and not cfg.get("invalid"):
            for name in cfg.get("channels", {}):
                init_cursor(db, tenant["id"], name)
    escalate(db, now.date())
    from cloudlens.core.enterprise_ops import escalate_notices, run_subscriptions

    escalate_notices(db, now)
    for row in tenants:
        org = row["id"]
        cfg = settings(org)
        try:
            run_subscriptions(db, org, row.get("account"), now)
        except Exception:
            logging.warning("Enterprise subscription unavailable")
        for provider in cfg.get("exports", {}):
            if provider not in ("aws", "azure"):
                continue
            try:
                pull(db, org, provider, "scheduler")
            except Exception:
                event(db, org, "scheduler", "sync.failed", provider)
        if cfg.get("enabled") is True and not cfg.get("invalid"):
            for channel, dest in cfg.get("channels", {}).items():
                try:
                    deliver(db, org, channel, dest)
                except Exception:
                    logging.warning("Enterprise delivery deferred for %s", channel)
                    event(db, org, "scheduler", "delivery.failed", channel[:50])


def preview_rows(db, org, provider, rows):
    from collections import defaultdict
    from decimal import Decimal, localcontext

    old = {}
    for i in range(0, len(rows), 250):
        part = rows[i : i + 250]
        params = (org, provider) + tuple(value for r in part for value in r[2:4])
        pairs = ",".join(["(%s,%s)"] * len(part))
        existing = db.query(
            """SELECT source,line_id,day,product,region,resource,amount,currency FROM ent_charge
            WHERE org=%s AND provider=%s AND (source,line_id) IN ("""
            + pairs
            + ")",
            params,
        )
        for r in existing:
            old[r["source"], r["line_id"]] = tuple(
                r[k] for k in ("day", "product", "region", "resource", "amount", "currency")
            )
    delta = defaultdict(Decimal)
    created = changed = 0
    with localcontext() as ctx:
        ctx.prec = 40
        for r in rows:
            before = old.get(r[2:4])
            if before is None:
                created += 1
            elif before != r[4:]:
                changed += 1
            if before:
                delta[before[-1]] -= before[-2]
            delta[r[-1]] += r[-2]
    return dict(
        created=created,
        changed=changed,
        unchanged=len(rows) - created - changed,
        start=min(r[4] for r in rows),
        end=max(r[4] for r in rows),
        delta={k: format(v, "f") for k, v in sorted(delta.items())},
    )


def test_delivery(db, org, actor, channel, request_id, destination):
    """An operator retries a failed probe with the same request ID."""
    key = (org, channel, request_id)
    with transaction(db):
        db.execute("INSERT IGNORE INTO ent_probe(org,channel,request_id) VALUES(%s,%s,%s)", key)
        row = db.query_one(
            "SELECT sent,attempts FROM ent_probe WHERE org=%s AND channel=%s AND request_id=%s FOR UPDATE", key
        )
        if row["sent"] or row["attempts"] >= 3:
            return dict(sent=bool(row["sent"]), attempts=row["attempts"], skipped=True)
        try:
            send(channel, destination, dict(org=org, id=request_id, action="delivery.test", detail="企业通知渠道测试"))
            ok = True
        except Exception:
            ok = False
        db.execute(
            "UPDATE ent_probe SET sent=%s,attempts=attempts+1 WHERE org=%s AND channel=%s AND request_id=%s", (ok, *key)
        )
        event(db, org, actor, "probe.sent" if ok else "probe.failed", channel + " " + request_id)
        return dict(sent=ok, attempts=row["attempts"] + 1, skipped=False)
