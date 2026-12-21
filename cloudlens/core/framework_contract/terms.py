"""Extract candidate terms from the positive rows of an Aliyun price appendix."""

import re
import unicodedata
from datetime import date


def compact(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


def appendix_terms(text):
    text = compact(text)
    result = []
    # Product code cells precede the target, unlike specification codes in parentheses.
    rows = list(re.finditer(r"\(([a-z][a-zA-Z0-9_]+)\)(?=指定定价项:|整单)", text))
    for i, match in enumerate(rows):
        end = rows[i + 1].start() if i + 1 < len(rows) else len(text)
        body = text[match.end() : end]
        price = re.search(r"(不限时长|(?:\d+个月|\d+年)(?:,(?:\d+个月|\d+年))*)(\d(?:\.\d+)?)折", body)
        if not price:
            continue
        scope = body[: price.start()]
        target = scope.split("以上条件下排除")[0].split("按指定地域")[0].split("更多条件")[0]
        target = target.removeprefix("指定定价项:").removesuffix("不限")
        term = dict(code=match[1], target=target, duration=price[1], payable=float(price[2]) / 10)
        if match[1] == "vm" and target == "实例":
            term["families"] = positive_families(scope)
        targets = [target]
        if target in ("数据盘", "ECS固定公网IP流量费"):
            second = "系统盘" if target == "数据盘" else "弹性公网IP出方向流量费"
            if f"指定定价项:{second}以上条件下排除" in body:
                targets.append(second)
        for item in targets:
            entry = dict(term, target=item)
            if entry not in result:
                result.append(entry)
    return result


def positive_families(text):
    families = set()
    for m in re.finditer(
        r"\(等于\)实例规格族:(.{1,500}?)(?=\(不等于\)|以上条件下排除|按指定地域|$)", compact(text), re.I
    ):
        families.update(re.findall(r"ecs\.[a-z0-9-]+(?=[()]|[,、]|$)", m[1].lower()))
    return sorted(families)


def signature_hint(text):
    dates = re.findall(r"日期:(\d{4}-\d{2}-\d{2})", compact(text))
    try:
        return max(date.fromisoformat(d) for d in dates).isoformat() if dates else None
    except ValueError:
        return None


def preview_charges(db, account_id, parsed):
    """List full-price billed objects for review. Daily totals cannot prove item-level entitlement."""
    rules = parsed["rules"]
    start = max(parsed.get("effective_from") or "", rules.get("pricing_from") or "")
    end = parsed.get("effective_to")
    if not start or not end or start > end:
        return []
    codes = {t["code"] for t in rules["price_terms"]}
    rows = db.query(
        """SELECT product_name, instance_id,
                  JSON_UNQUOTE(JSON_EXTRACT(raw_data,'$.CommodityCode')) AS commodity,
                  SUM(pretax_amount) AS amount, MAX(billing_date) AS last_day
           FROM bill_items WHERE account_id=%s AND currency='CNY'
           AND billing_date BETWEEN %s AND %s AND pretax_amount>0 AND invoice_discount=0
           AND CAST(JSON_UNQUOTE(JSON_EXTRACT(raw_data,'$.PretaxGrossAmount')) AS DECIMAL(26,12))=pretax_amount
           GROUP BY product_name, instance_id, commodity ORDER BY amount DESC""",
        (account_id, start, end),
    )
    for row in rows:
        row["listed"] = row["commodity"] in codes
    return rows


def mixed_orders(db, account_id, parsed):
    start = max(parsed.get("effective_from") or "", parsed["rules"].get("pricing_from") or "")
    end = parsed.get("effective_to")
    if not start or not end or start > end:
        return []
    return db.query(
        """SELECT billing_date AS last_day, instance_id, product_name,
            JSON_UNQUOTE(JSON_EXTRACT(raw_data,'$.CommodityCode')) AS commodity,
            SUM(pretax_amount) AS amount FROM bill_items
            WHERE account_id=%s AND currency='CNY' AND subscription_type='Subscription'
            AND billing_date BETWEEN %s AND %s AND pretax_amount>0 AND invoice_discount>0
            GROUP BY billing_date,instance_id,product_name,commodity ORDER BY billing_date DESC""",
        (account_id,start,end))
