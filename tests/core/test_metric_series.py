import json
from datetime import datetime, timezone
from unittest.mock import Mock

import pytest

from cloudlens.core.monitor import CloudMonitor
from cloudlens.core.services.metric_series import HOUR, collect, hourly

END = datetime(2026, 12, 19, tzinfo=timezone.utc)
MS = int(END.timestamp() * 1000)


class Cache:
    def __init__(self):
        self.rows = {}

    def get(self, key, account, region):
        return self.rows.get((key, account, region))

    def set(self, key, account, data, region):
        self.rows[key, account, region] = data


def point(ts, value=0):
    return dict(instanceId="i", timestamp=ts, Average=value, Maximum=value)


def read(client, cache, days=7, scope="ak"):
    return collect(client, cache, "account", scope, "cn", "ns", "metric", "instanceId", "i", END, days)


def full(req):
    q = req.get_query_params()
    return json.dumps(dict(Datapoints=[point(t) for t in range(q["StartTime"] + HOUR, q["EndTime"] + 1, HOUR)]))


def test_missing_hour_repair_and_rolling_windows():
    client, cache = Mock(), Cache()
    call = client.do_action_with_exception
    call.return_value = json.dumps(dict(Datapoints=[point(MS - i * HOUR) for i in range(168) if i != 3]))
    assert read(client, cache)["status"] == "partial"
    call.side_effect = full
    assert read(client, cache)["samples"] == 168
    params = call.call_args.args[0].get_query_params()
    assert params["EndTime"] - params["StartTime"] == HOUR
    for d in [30, 90]:
        result = read(client, cache, d)
        assert result["samples"] == 24 * d and result["status"] == "complete"
        assert result["p95"] == result["peak"] == 0
    count = call.call_count
    assert read(client, cache, 7)["samples"] == 168
    assert call.call_count == count
    read(client, cache, scope="different")
    assert call.call_count == count + 1


def test_pages_duplicates_and_token_loop():
    client = Mock()
    page = json.dumps(dict(Datapoints=json.dumps([point(MS)]), NextToken="page2"))
    client.do_action_with_exception.side_effect = [page, json.dumps(dict(Datapoints=[point(MS)]))]
    assert read(client, None)["samples"] == 1
    assert client.do_action_with_exception.call_args.args[0].get_query_params()["NextToken"] == "page2"
    client.do_action_with_exception.side_effect = [page, page]
    assert read(client, None)["status"] == "request_failed"


def test_reject_invalid_and_conflicting_points():
    rows = [
        point(MS),
        point(MS, 2),
        point(MS - HOUR, -1),
        point(MS - 2 * HOUR, float("nan")),
        dict(point(MS - 3 * HOUR), instanceId="other"),
        point(MS - 1),
        point(MS + HOUR),
        point(MS - 4 * HOUR),
    ]
    assert hourly(rows, "instanceId", "i", MS - 4 * HOUR, MS) == {}


@pytest.mark.parametrize(
    "payload,status",
    [
        ({"Datapoints": []}, "no_samples"),
        ({"Success": False, "Code": "Forbidden.RAM"}, "permission_denied"),
        ({"Code": "MetricNotFound"}, "unsupported"),
        ({"Code": 400}, "request_failed"),
        ({"Datapoints": [{"instanceId": "i", "Average": 0}]}, "no_samples"),
    ],
)
def test_absence_is_not_zero(payload, status):
    cms = CloudMonitor(Mock(access_key_id="test", access_key_secret="test"))
    cms.client = Mock()
    cms.client.do_action_with_exception.return_value = json.dumps(payload)
    for product, key in [("ecs", "cpu"), ("rds", "storage"), ("slb", "connections")]:
        result = cms.resource_metrics(product, "i")
        assert result[key + "_status"] == status
        assert result["max_" + key] is None and result["avg_" + key] is None


def test_real_zero_and_timeout():
    cms = CloudMonitor(Mock(access_key_id="test", access_key_secret="test"))
    cms.client = Mock()
    cms.client.do_action_with_exception.side_effect = full
    assert cms.get_slb_metrics("i")["max_traffic_in"] == 0
    cms.client.do_action_with_exception.side_effect = TimeoutError()
    assert cms.get_rds_metrics("i")["cpu_status"] == "request_failed"


def test_legacy_analyzers_do_not_mark_absent_samples_idle():
    from cloudlens.resource_modules.rds_analyzer import RDSAnalyzer
    from cloudlens.resource_modules.slb_analyzer import SLBAnalyzer

    assert not RDSAnalyzer.is_rds_idle(None, {"CPU利用率": 0})
    assert SLBAnalyzer.is_slb_idle(None, {}, {}) == (False, [])


def test_history_failure_falls_back_to_live():
    client, cache = Mock(), Mock()
    cache.get.side_effect = RuntimeError()
    client.do_action_with_exception.side_effect = full
    assert read(client, cache)["status"] == "complete"
    cache.set.assert_not_called()


def test_partial_does_not_expose_peak_and_p95_uses_hourly_averages():
    cms = CloudMonitor(Mock(access_key_id="test", access_key_secret="test"))
    cms.client = Mock()

    def respond(req):
        pts = json.loads(full(req))["Datapoints"]
        for i, p in enumerate(pts):
            p.update(Average=i, Maximum=99)
        if req.get_query_params()["MetricName"] == "MemoryUsage":
            pts.pop()
        return json.dumps(dict(Datapoints=pts))

    cms.client.do_action_with_exception.side_effect = respond
    data = cms.get_rds_metrics("i", 1)
    assert data["p95_cpu"] == 22 and data["max_cpu"] == 99
    assert data["memory_status"] == "partial" and data["max_memory"] is None
    assert data["memory_samples"] == 23


@pytest.mark.parametrize(
    "product,key",
    [
        ("nas", "fileSystemId"),
        ("oss", "BucketName"),
        ("nat_gw", "instanceId"),
        ("redis", "instanceId"),
        ("eip", "instanceId"),
    ],
)
def test_product_dimensions(product, key):
    cms = CloudMonitor(Mock(access_key_id="test", access_key_secret="test"))
    cms.client = Mock()
    cms.client.do_action_with_exception.return_value = '{"Datapoints":[]}'
    data = cms.resource_metrics(product, "id")
    assert "no_samples" in data.values()
    for call in cms.client.do_action_with_exception.call_args_list:
        assert json.loads(call.args[0].get_query_params()["Dimensions"]) == [{key: "id"}]


def test_metrics_route(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from cloudlens.core import monitor
    from web.backend.api.v1 import resources

    account = Mock(provider="aliyun", access_key_id="test", access_key_secret="test")
    monkeypatch.setattr(resources, "_get_provider_for_account", lambda account: (None, "test"))
    monkeypatch.setattr(resources, "ConfigManager", lambda: Mock(get_account=lambda name: account))
    monkeypatch.setattr(resources, "CacheManager", lambda **kwargs: Cache())
    client = Mock()
    client.do_action_with_exception.side_effect = full
    monkeypatch.setattr(monitor, "AcsClient", lambda *args: client)
    app = FastAPI()
    app.include_router(resources.router)
    browser = TestClient(app)
    path = "/api/resources/i/metrics"
    assert browser.get(path + "?days=91").status_code == 422
    result = browser.get(path + "?days=90&resource_type=rds").json()
    assert result["data"]["storage_samples"] == 2160
    assert browser.get(path + "?resource_type=ack").json()["status"] == "unsupported"
    account.provider = "aws"
    assert browser.get(path).json()["status"] == "unsupported"
