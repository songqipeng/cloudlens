from types import SimpleNamespace as Obj
from unittest.mock import Mock

from cloudlens.core.services.oss_lifecycle import bucket_evidence
from cloudlens.resource_modules.oss_analyzer import OSSAnalyzer


def test_unknown_and_zero_are_distinct():
    bucket = Mock()
    bucket.get_bucket_stat.side_effect = PermissionError
    bucket.get_bucket_lifecycle.side_effect = PermissionError
    assert bucket_evidence(bucket) == dict(standard_bytes=None, objects=None, rules=None)
    bucket.get_bucket_stat.side_effect = None
    bucket.get_bucket_stat.return_value = Obj(standard_storage=0, standard_object_count=0)
    assert bucket_evidence(bucket) == dict(standard_bytes=0, objects=0, rules=None)


def test_only_enabled_rules_no_prefix_exposed():
    bucket = Mock()
    bucket.get_bucket_stat.return_value = Obj(standard_storage=500, standard_object_count=1)
    transition = Obj(storage_class="IA", days=30, is_access_time=True)
    bucket.get_bucket_lifecycle.return_value = Obj(
        rules=[
            Obj(status="Disabled"),
            Obj(status="Enabled", prefix="private", expiration=Obj(days=90), storage_transitions=[transition]),
        ]
    )
    assert bucket_evidence(bucket) == dict(
        standard_bytes=500, objects=1, rules=[dict(expires=90, transitions=[dict(tier="IA", days=30, access=True)])]
    )


def test_small_bucket_and_missing_samples_do_not_imply_idle():
    analyzer = OSSAnalyzer.__new__(OSSAnalyzer)
    assert not analyzer.is_oss_idle({})
    assert not analyzer.is_oss_idle({"存储容量": 1, "请求峰值": 1})
    assert analyzer.is_oss_idle({"请求峰值": 0})
    assert "建议删除" not in analyzer.get_optimization_suggestion({}, "test")


def test_inventory_retains_actual_regions(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "oss2.BucketIterator",
        lambda service: [
            Obj(name="bucket-a", location="oss-cn-hongkong", creation_date=None),
            Obj(name="bucket-b", location="oss-cn-beijing", creation_date=None),
        ],
    )
    analyzer = OSSAnalyzer("test-id", "test-secret", "tenant")
    assert analyzer.get_all_regions() == ["cn-beijing", "cn-hongkong"]
    assert [b["BucketName"] for b in analyzer.get_instances("cn-beijing")] == ["bucket-b"]
