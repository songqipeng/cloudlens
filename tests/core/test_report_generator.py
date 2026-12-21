"""验证当前报告 API 的导出内容。"""
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook

from cloudlens.core.report_generator import ReportGenerator


@pytest.fixture
def instance():
    return SimpleNamespace(
        id="i-001", name="A & B", region="cn-hangzhou", spec="small",
        status=SimpleNamespace(value="Running"), public_ips=[],
    )


def test_escape_html(instance):
    html = ReportGenerator.generate_html("<script>", {"ecs": [instance]})
    assert "&lt;script&gt;" in html
    assert "A &amp; B" in html


def test_generate_html_report_empty(tmp_path):
    path = tmp_path / "empty.html"
    ReportGenerator.save_html(ReportGenerator.generate_html("test", {"rds": []}), path)
    html = path.read_text()
    assert "RDS" in html and '<div class="number">0</div>' in html


def test_generate_html_report_with_data(instance):
    html = ReportGenerator.generate_html("test", {"idle": [(instance, ["闲置"])]})
    assert "i-001" in html and "闲置" in html


def test_generate_excel_report(instance, tmp_path):
    path = tmp_path / "report.xlsx"
    ReportGenerator.generate_excel("test", {"rds": [instance]}, str(path))
    book = load_workbook(path)
    assert book["RDS实例"]["A2"].value == instance.id
    book.close()


def test_generate_combined_report(instance):
    html = ReportGenerator.generate_html("test", {"ecs": [instance], "rds": [instance]})
    assert "ECS 实例" in html and "RDS 实例" in html and instance.id in html
