from datetime import date
from decimal import Decimal
from io import BytesIO
from unittest.mock import Mock

import pytest
from fastapi import UploadFile, HTTPException

from web.backend.api.v1 import operations as api
from web.backend.services.invoice_import import parse, compare

HEADER = "\ufeff账号,账期,发票号码,税前金额\r\n"


def batch(*items):
    return (HEADER + "\n".join("demo,2026-12," + line for line in items)).encode()


def test_red_notes_and_duplicates():
    prior = {"001": dict(rev=1, payload=dict(period="2026-12", amount="3"))}
    plan = compare(parse(batch("001,3.00", "002,50.01", "003,-1.23")), "demo", "2026-12", prior, Decimal(100))
    assert plan["added"] == 2 and plan["skipped"] == 1
    assert plan["projected"] == "51.78" and plan["gap"] == "48.22"
    assert plan["lines"][1]["number"] == "002"
    rows = parse(batch("001,4", "002,1", "002,1", "003,2.223", "004,NaN", "=bad,2", "005,0"))
    plan = compare(rows, "demo", "2026-12", prior, Decimal(100))
    assert plan["errors"] == 7 and plan["projected"] is None
    assert plan["lines"][1]["line"] == 3


@pytest.mark.parametrize("raw", [b"bad", b"\xff", batch(), batch(*["123,1"] * 501), b" " * 1048577])
def test_invalid_register(raw):
    with pytest.raises(HTTPException):
        parse(raw)


def test_invoice_import_transaction(monkeypatch):
    db = Mock()
    db.query_one.return_value = None
    db.query.return_value = []
    snap = (db, "key", date(2026, 12, 20), {date(2026, 12, 1): Decimal("100")}, None)
    monkeypatch.setattr(api, "args", lambda account: (snap, None))
    save = Mock()
    monkeypatch.setattr(api.ops, "put", save)

    def send(data, token=None):
        return api.import_invoices("demo", "2026-12", UploadFile(BytesIO(data)), token, "tester")

    data = batch("001,3", "002,-1")
    plan = send(data)
    save.assert_not_called()
    assert send(data.replace(b"demo", b"wrong"))["errors"] == 2
    assert send(data.replace(b"2026-12", b"2026-10"))["errors"] == 2
    with pytest.raises(HTTPException) as e:
        send(batch("001,7"), plan["token"])
    assert e.value.status_code == 409
    db.rollback.assert_called_once()
    save.assert_not_called()
    assert send(data, plan["token"])["added"] == 2
    db.commit.assert_called_once()
    assert save.call_count == 2
    db.query.return_value = [dict(subject="003", payload={"period": "2026-12", "amount": "1"}, rev=1)]
    with pytest.raises(HTTPException) as stale:
        send(data, plan["token"])
    assert stale.value.status_code == 409
    db.query_one.return_value = {"rev": 1}
    with pytest.raises(HTTPException) as locked:
        send(data, plan["token"])
    assert locked.value.status_code == 409
    assert save.call_count == 2


def make_xlsx(number="00001234567890123456", amount=-12.34, extra=False):
    from openpyxl import load_workbook

    book = load_workbook(BytesIO(api.invoice_template().body))
    sheet = book.active
    assert sheet["C2"].number_format == "@"
    for i, v in enumerate(["demo", "2026-12", number, amount], 1):
        sheet.cell(3, i, v)
    if extra:
        book.create_sheet("another")
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()


def test_xlsx_preview_and_export(monkeypatch):
    from openpyxl import load_workbook

    raw = make_xlsx()
    assert parse(raw) == [(3, ["demo", "2026-12", "00001234567890123456", "-12.34"])]
    db = Mock()
    db.query_one.return_value = None
    db.query.return_value = []
    monkeypatch.setattr(
        api, "args", lambda account: ((db, "demo", date(2026, 12, 20), {date(2026, 12, 2): Decimal("40")}, None), None)
    )

    def upload(data):
        return UploadFile(BytesIO(data))

    plan = api.import_invoices("demo", "2026-12", upload(raw))
    assert plan["gap"] == "52.34"
    review = api.invoice_review("demo", "2026-12", upload(raw), plan["token"])
    sheet = load_workbook(BytesIO(review.body)).active
    assert sheet["C2"].value == "00001234567890123456"
    assert sheet["E2"].value == 3 and sheet["F2"].value == "新增红票"
    with pytest.raises(HTTPException) as changed:
        api.invoice_review("demo", "2026-12", upload(make_xlsx(amount=10)), plan["token"])
    assert changed.value.status_code == 409
    db.execute.assert_not_called()


@pytest.mark.parametrize("fields", [{"number": 123}, {"amount": "=10+2"}, {"extra": True}])
def test_excel_rejects_ambiguous_data(fields):
    with pytest.raises(HTTPException) as e:
        parse(make_xlsx(**fields))
    assert e.value.status_code == 422


def test_review_untrusted_values_are_text():
    from openpyxl import load_workbook
    from web.backend.services.invoice_import import workbook

    rows = parse(batch("=2+2,500", "123,=1+1"))
    plan = compare(rows, "demo", "2026-12", {}, Decimal(1))
    sheet = load_workbook(BytesIO(workbook(rows, plan))).active
    assert sheet["C2"].data_type == sheet["D3"].data_type == "s"
