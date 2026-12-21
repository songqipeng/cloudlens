"""Compare a CSV or XLSX invoice register with the account's versioned ledger."""

import csv
import hashlib
import io
import json
import re
import zipfile
from collections import Counter
from decimal import Decimal

from fastapi import HTTPException

HEADER = ["账号", "账期", "发票号码", "税前金额"]
LIMIT = 1024 * 1024


def parse(raw):
    if len(raw) > LIMIT:
        raise HTTPException(413, "文件超过 1 MB")
    if raw.startswith(b"PK"):
        return parse_excel(raw)
    try:
        reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        if [s.strip() for s in next(reader, [])] != HEADER:
            raise HTTPException(422, "表头应依次为账号、账期、发票号码、税前金额")
        rows = []
        for row in reader:
            if not row:
                continue
            if len(rows) >= 500:
                raise HTTPException(422, "每批最多 500 行")
            rows.append((reader.line_num, [s.strip() for s in row]))
    except (UnicodeDecodeError, csv.Error):
        raise HTTPException(422, "请使用 UTF-8 编码的标准 CSV 文件") from None
    if not rows:
        raise HTTPException(422, "文件没有明细行")
    return rows


def compare(rows, account, period, records, booked):
    counts = Counter(row[2] for _, row in rows if len(row) == 4)
    lines = []
    total = Decimal(0)
    active = {k: r for k, r in records.items() if r["payload"]["period"] == period and not r["payload"].get("void")}
    existing = sum((Decimal(str(r["payload"]["amount"])) for r in active.values()), Decimal(0))
    for index, row in rows:
        number = row[2] if len(row) == 4 else ""
        prior = records.get(number)
        action = "error"
        amount = None
        if len(row) != 4:
            reason = "列数不符"
        elif row[0] != account:
            reason = "账号不一致"
        elif row[1] != period:
            reason = "账期不一致"
        elif not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_/-]{0,99}", number):
            reason = "票号格式错误"
        elif counts[number] > 1:
            reason = "文件内票号重复"
        elif not re.fullmatch(r"-?[0-9]{1,14}(?:\.[0-9]{1,2})?", row[3]) or not Decimal(row[3]):
            reason = "金额须为非零数，最多两位小数"
        else:
            amount = Decimal(row[3])
            if not prior:
                action, reason = "add", "新增红票" if amount < 0 else "新增"
                total += amount
            elif prior["payload"]["period"] != period:
                reason = "已登记至 " + prior["payload"]["period"]
            elif prior["payload"].get("void"):
                reason = "已作废，请单独核实后登记"
            elif Decimal(str(prior["payload"]["amount"])) != amount:
                reason = "与已登记金额 " + str(prior["payload"]["amount"]) + " 不一致"
            else:
                action, reason = "skip", "已登记，跳过"
        lines.append(
            dict(
                line=index,
                number=number[:100],
                amount=str(amount) if amount is not None else None,
                action=action,
                reason=reason,
            )
        )
    errors = sum(x["action"] == "error" for x in lines)
    projected = existing + total
    evidence = [account, period, rows, lines, str(booked), sorted((k, r["rev"]) for k, r in active.items())]
    token = hashlib.sha256(json.dumps(evidence, ensure_ascii=False).encode()).hexdigest()
    return dict(
        lines=lines,
        token=token,
        errors=errors,
        added=sum(x["action"] == "add" for x in lines),
        skipped=sum(x["action"] == "skip" for x in lines),
        total=str(total),
        projected=str(projected) if not errors else None,
        gap=str(booked - projected) if not errors else None,
    )


def parse_excel(raw):
    from openpyxl import load_workbook
    from contextlib import closing

    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entries = archive.infolist()
            if len(entries) > 128 or sum(x.file_size for x in entries) > 8 * LIMIT:
                raise HTTPException(413, "工作簿展开后过大，请使用空白模板")
            if any(x.filename.lower().endswith("vbaproject.bin") for x in entries):
                raise HTTPException(422, "不支持带宏的工作簿")
        with closing(load_workbook(io.BytesIO(raw), read_only=True, keep_links=False, data_only=False)) as book:
            if len(book.sheetnames) != 1 or len(book.worksheets) != 1:
                raise HTTPException(422, "请仅保留一张发票明细工作表")
            sheet = book.worksheets[0]
            sheet.reset_dimensions()
            rows = []
            for index, cells in enumerate(sheet.iter_rows(), 1):
                if index > 2000:
                    raise HTTPException(422, "工作表行号超过 2000，请删除多余空行")
                if any(c.data_type in ("f", "e") for c in cells):
                    raise HTTPException(422, f"第 {index} 行存在公式或错误值，请粘贴为值")
                values = [c.value for c in cells]
                while values and values[-1] is None:
                    values.pop()
                if index == 1:
                    if [str(v).strip() for v in values] != HEADER:
                        raise HTTPException(422, "首行应依次为账号、账期、发票号码、税前金额")
                    continue
                if not values:
                    continue
                if len(rows) >= 500:
                    raise HTTPException(422, "每批最多 500 行")
                if len(values) > 2 and values[2] is not None and not isinstance(values[2], str):
                    raise HTTPException(422, f"第 {index} 行票号不是文本，请按原票重新填写以免丢位")
                if len(values) == 4 and isinstance(values[3], (float, int)) and not isinstance(values[3], bool):
                    if abs(values[3]) >= 10**13:
                        raise HTTPException(422, f"第 {index} 行金额超过 Excel 安全精度，请改用文本")
                    values[3] = format(Decimal(str(values[3])), "f")
                rows.append((index, ["" if v is None else str(v).strip() for v in values]))
            if not rows:
                raise HTTPException(422, "文件没有明细行")
            return rows
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "无法读取工作簿，请使用未加密的标准 XLSX 模板") from exc


def workbook(rows=None, plan=None):
    """Create a blank register or an annotated copy of the exact preview."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

    book = Workbook()
    sheet = book.active
    sheet.title = "核对明细" if plan else "发票登记"
    header = HEADER + ["原文件行号", "核对结果"] if plan else HEADER
    sheet.append(header)
    for col, width in zip("ABCDEF", [22, 16, 36, 22, 14, 50][: len(header)]):
        sheet.column_dimensions[col].width = width
    for cell in sheet[1]:
        cell.fill = PatternFill("solid", fgColor="163653")
        cell.font = Font(color="FFFFFF", bold=True)
        cell.alignment = Alignment(vertical="center")
    sheet.row_dimensions[1].height = 24
    sheet.freeze_panes = "A2"
    if plan:
        colors = {"error": "FCE1DC", "skip": "E7EDF3", "add": "DAF3EA"}
        for n, ((line, values), item) in enumerate(zip(rows, plan["lines"]), 2):
            for j, value in enumerate(values[:4], 1):
                cell = sheet.cell(n, j, ILLEGAL_CHARACTERS_RE.sub("", value))
                cell.data_type = "s"
                cell.number_format = "@"
            sheet.cell(n, 5, line)
            result = sheet.cell(n, 6, item["reason"])
            result.fill = PatternFill("solid", fgColor=colors[item["action"]])
        sheet.auto_filter.ref = sheet.dimensions
    else:
        for row in sheet.iter_rows(min_row=2, max_row=501, max_col=4):
            for cell in row:
                cell.number_format = "@" if cell.column != 4 else "0.00"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
