from web.backend.api.v1 import resources


def _inventory(monkeypatch):
    rows = [
        {"id": "i-first", "status": "Running", "region": "x", "cost": 42},
        {"id": "i-second", "status": "Stopped", "region": "y", "cost": 1},
        {"id": "i-other", "status": "Running", "region": "x", "cost": 3},
    ]

    class Cache:
        def __init__(self, ttl_seconds):
            pass

        def get(self, resource_type, account_name):
            assert account_name == "scope"
            return rows if resource_type == "ecs" else []

    monkeypatch.setattr(resources, "CacheManager", Cache)
    monkeypatch.setattr(resources, "_get_provider_for_account", lambda account: (None, "scope"))
    return rows


def test_filters_before_pagination_and_sort_is_local(monkeypatch):
    original = _inventory(monkeypatch)
    result = resources.list_resources(type="ecs", page=1, pageSize=1, account="test", sortBy="cost",
                                      sortOrder="asc", filter="I-", status="Running", region="x",
                                      force_refresh=False)
    assert result["data"][0]["id"] == "i-other"
    assert result["pagination"]["total"] == 2
    assert result["facets"]["region"] == ["x", "y"]
    assert original[0]["id"] == "i-first"


def test_cached_search_scoped_and_minimal(monkeypatch):
    _inventory(monkeypatch)
    assert resources.search_cached_resources("I-SECOND", "test")["data"] == [
        {"id": "i-second", "name": None, "type": "ecs"}
    ]
    assert resources.search_cached_resources("  ", "test")["data"] == []


def test_export_route_precedes_dynamic_detail():
    paths = [route.path for route in resources.router.routes]
    assert paths.index("/api/resources/export") < paths.index("/api/resources/{resource_id}")
