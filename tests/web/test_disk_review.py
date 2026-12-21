from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from web.backend.api.v1 import disk_review as review


def test_disk_period_cost_and_missing_coverage():
    bills = [
        dict(instance_id="d1", billing_date="2026-12-01", amount=Decimal("12.11")),
        dict(instance_id="d1", billing_date="2026-12-02", amount=Decimal("-1.01")),
        dict(instance_id="other", billing_date="2026-12-01", amount=Decimal("999")),
    ]
    disks = [{"id": "d1"}, {"id": "d2"}]
    today = date(2026, 12, 3)
    valid = {date(2026, 12, 1), date(2026, 12, 2)}
    result = review.summarize(disks, bills, valid, today)
    assert result["items"][0]["amount"] == Decimal("11.10")
    assert result["items"][0]["yesterday"] == Decimal("-1.01")
    assert result["items"][1]["amount"] is None
    result = review.summarize(disks, bills, {date(2026, 12, 1)}, today)
    assert result["missing"] == [date(2026, 12, 2)]
    assert all(d["amount"] is None and d["yesterday"] is None for d in result["items"])


def test_month_boundary_and_partial_regions(monkeypatch):
    from cloudlens.core.services.analysis_service import AnalysisService

    config = SimpleNamespace(provider="aliyun", access_key_id="key", access_key_secret="secret")
    db = Mock()
    db.query.return_value = []
    monkeypatch.setattr(review, "get_account", lambda account: config)
    monkeypatch.setattr(AnalysisService, "_get_all_regions", lambda *args, **kwargs: ["a", "b"])
    monkeypatch.setattr(review, "snapshot", lambda config, required: (db, "scope", date(2027, 1, 1), {}, {}))

    def scan(config, region):
        if region == "a":
            raise RuntimeError("upstream")
        return [{"id": "d1", "state": "detached", "charge": "PostPaid"}]

    monkeypatch.setattr(review, "regional_inventory", scan)
    result = review.review("one", "all")["data"]
    assert result["failed"] == ["a"] and result["checked"] == 1
    assert db.query.call_args.args[1] == ("scope", "2026-12-01", "2027-01-01")
    with pytest.raises(HTTPException) as exc:
        review.review("one", "other")
    assert exc.value.status_code == 422


def test_capacity_requires_identity_and_current_attachment():
    from cloudlens.core.services.disk_review import HOUR, filesystems, stamp

    end = stamp("2026-12-20T10:00:00Z")
    disk = dict(DiskId="d-abc", InstanceId="i", Status="In_use", AttachedTime="2026-12-20T08:05:00Z")
    point = dict(instanceId="i", timestamp=end, Average=0, Maximum=1, device="/dev/nvme0n1p1", id_serial="abc")
    rows = [
        point,
        point,
        dict(point, timestamp=end - HOUR),
        dict(point, id_serial="other", Maximum=95),
        dict(point, instanceId="other", Maximum=98),
        dict(point, device="/dev/nvme0n1p2", Maximum=83),
    ]
    data = filesystems(disk, rows, end - 2 * HOUR, end)
    assert len(data) == 2 and data[0]["latest"] == 0 and data[0]["samples"] == 1
    assert data[0]["peak"] == 1 and data[1]["peak"] == 83
    assert not filesystems(disk, [dict(point, id_serial="")], end - HOUR, end)
    assert not filesystems(dict(disk, AttachedTime=None), rows, end - HOUR, end)


def test_disk_io_independent_of_capacity():
    from cloudlens.core.services.disk_review import HOUR, performance, stamp

    end = stamp("2026-12-20T10:00:00Z")
    disk = dict(DiskId="d", IOPS=100, Throughput=10)
    row = dict(DiskId="d", TimeStamp="2026-12-20T10:00:00Z", IOPSTotal=80, BPSTotal=1048576)
    data = performance(disk, [row, row, dict(row, DiskId="other", IOPSTotal=1000)], end - HOUR, end)
    assert data["iops"]["load"] == 80 and data["throughput"]["load"] == 10
    assert data["iops"]["samples"] == 1
    assert performance(disk, [row, dict(row, IOPSTotal=3)], end - HOUR, end)["iops"]["load"] is None
    assert performance(dict(disk, IOPS=0), [row], end - HOUR, end)["iops"]["load"] is None


def test_no_unsafe_detachment():
    from cloudlens.core.services.disk_review import attachment, describe

    d = dict(Status="Available", Type="data", DiskId="d", Size=30, Category="cloud_essd", PerformanceLevel="PL1")
    assert attachment(d) == "detached" and describe(d, "cn")["level"] == "PL1"
    for fields in [
        dict(Type="system"),
        dict(InstanceId="i"),
        dict(Status="Attaching"),
        dict(MountInstances={"MountInstance": [{"InstanceId": "i"}]}),
    ]:
        assert attachment(dict(d, **fields)) == "verify"


def test_inventory_survives_billing_failure(monkeypatch):
    monkeypatch.setattr(review, "get_account", lambda _: Mock())
    monkeypatch.setattr(review, "regions_for", lambda _: ["r"])
    rows = [
        dict(id="d", charge="PostPaid", state="detached"),
        dict(id="p", charge="PrePaid", state="detached"),
        dict(id="i", charge="PostPaid", state="attached"),
    ]
    monkeypatch.setattr(review, "regional_inventory", lambda *_: rows)
    monkeypatch.setattr(review, "snapshot", Mock(side_effect=ConnectionError()))
    data = review.review("a", "all")["data"]
    assert data["billing_error"] and len(data["inventory"]) == 3
    assert [r["id"] for r in data["items"]] == ["d"] and data["items"][0]["amount"] is None


def test_attachment_change_discards_report(monkeypatch):
    monkeypatch.setattr(review, "get_account", lambda _: Mock())
    monkeypatch.setattr(review, "regions_for", lambda _: ["r"])
    d = dict(DiskId="d", Type="data", Size=100, Category="cloud_auto", Status="In_use", InstanceId="i")
    monkeypatch.setattr(review, "inventory", Mock(side_effect=[[d], [dict(d, InstanceId="other")]] * 2))
    monkeypatch.setattr(review, "assess", lambda *_: {"days": 7})
    with pytest.raises(HTTPException) as exc:
        review.capacity("a", "r", "d", 7)
    assert exc.value.status_code == 409
    assert review.batch("a", "r", "d")["data"] == {}
    with pytest.raises(HTTPException):
        review.batch("a", "r", ",".join(str(i) for i in range(51)))
