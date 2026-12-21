# -*- coding: utf-8 -*-
"""框架合同 PDF 解析单测（有样例 PDF 时跑完整断言）"""

from pathlib import Path

import pytest

from cloudlens.core.framework_contract.parser import (
    _parse_discount,
    parse_framework_contract_pdf,
)

SAMPLE = Path("/Users/songqipeng/Downloads/103a4e3246ae2132fb96000o.pdf")
SAMPLE_ALT = Path(__file__).resolve().parents[2] / "artifacts" / "samples" / "framework-contract.pdf"


def test_parse_discount_prefers_decimal_over_substring():
    """4.5折 不得被「5折」子串误解析为 0.50。"""
    assert _parse_discount("优惠幅度为4.5折") == 0.55
    assert _parse_discount("优惠幅度为5折") == 0.50
    assert _parse_discount("优惠幅度为6折") == 0.40


@pytest.mark.skipif(
    not SAMPLE.exists() and not SAMPLE_ALT.exists(),
    reason="无样例框架合同 PDF",
)
def test_parse_aliyun_framework_pdf():
    path = SAMPLE if SAMPLE.exists() else SAMPLE_ALT
    result = parse_framework_contract_pdf(path.read_bytes())
    assert result["contract_no"]
    assert result["cloud_uid"]
    assert result["effective_from"]
    assert result["effective_to"]
    assert result["rules"]["framework_discount"] == 0.5
    products = result["rules"]["products"]
    assert any("ECS" in (p.get("label") or "") for p in products)
    ecs = next(p for p in products if "ECS" in (p.get("label") or ""))
    fams = set(ecs.get("instance_families") or [])
    assert "ecs.r8i" in fams
    assert "ecs.hfr9i" in fams or "ecs.g7" in fams
    assert 3 in ecs["allowed_months"] and 6 in ecs["allowed_months"]


def test_attachment_conditions_are_scoped():
    from cloudlens.core.framework_contract.terms import appendix_terms, positive_families, signature_hint

    text = """日期：2026-10-12
    (vm)指定定价项：实例更多条件：(等于)实例规格族:ecs.g6e(ecs.g6e)
    (不等于)GPU以上条件下排除部分规格:实例规格族等于ecs.c7
    按指定地域设置优惠:中国香港不限时长5折暂无
    (emrpre)指定定价项:vcpu配置按指定地域设置优惠:中国香港不限时长6.5折暂无
    (sls)指定定价项:短信通知按指定地域设置优惠:中国香港不限时长7折暂无"""
    assert signature_hint(text) == "2026-10-12"
    assert positive_families(text) == ["ecs.g6e"]
    terms = appendix_terms(text)
    assert [r["payable"] for r in terms] == [0.5, 0.65, 0.7]
    assert terms[0]["families"] == ["ecs.g6e"]
    assert terms[0]["duration"] == "不限时长"


def test_preview_scoped_to_account_and_exact_commodity():
    from cloudlens.core.framework_contract.terms import preview_charges

    class Bills:
        def query(self, sql, args):
            assert args == ("account", "2026-10-12", "2027-05-17")
            return [{"commodity": "sls"}, {"commodity": "sls_dataingest_public_cn"}]

    parsed = {
        "effective_from": "2026-05-18",
        "effective_to": "2027-05-17",
        "rules": {"pricing_from": "2026-10-12", "price_terms": [{"code": "sls"}]},
    }
    assert [r["listed"] for r in preview_charges(Bills(), "account", parsed)] == [True, False]


def test_subscription_items_opt_in(monkeypatch):
    import json
    from cloudlens.core.bill_fetcher import BillFetcher
    from unittest.mock import Mock

    fetcher = BillFetcher("test", "test")
    client = Mock()
    monkeypatch.setattr(fetcher, "_client", client)
    client.do_action_with_exception.return_value = json.dumps(
        {"Success": True, "Data": {"TotalCount": 1, "Items": {"Item": [{"BillingDate": "2026-10-22"}]}}}
    )
    for enabled in (False, True):
        fetcher.fetch_instance_bill(
            "2026-10", billing_date="2026-10-22", granularity="DAILY", strict=True, subscription_items=enabled
        )
        params = client.do_action_with_exception.call_args.args[0].get_query_params()
        assert ("IsBillingItem" in params) == enabled
        assert params.get("SubscriptionType") == ("Subscription" if enabled else None)
