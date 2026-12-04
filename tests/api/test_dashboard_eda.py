import pytest

from app.dashboard.eda import analyze, describe
from app.dashboard.html_report import render_snapshot
from app.dashboard.report import build_report


def rows(counts):
    return [dict(id=i, name="<script>test</script>", status="Đang ra", actual=n,
                 recorded=n + int(i == 0), missing_author=i == 0, missing_synopsis=i == 0)
            for i, n in enumerate(counts)]


def test_descriptive_statistics_and_empty_groups():
    profile = describe([0, 2, 4, 6])
    assert profile == dict(n=4, minimum=0, q1=1.5, median=3, mean=3, q3=4.5,
                           maximum=6, std=pytest.approx(5 ** 0.5))
    assert describe([7])["std"] == 0
    assert describe([])["median"] is None
    assert "Không có truyện cần rà soát" in render_snapshot(build_report([], "published"))


def test_outlier_group_threshold_and_quality_overlap():
    report = build_report(rows([10] * 7 + [101]), "published")
    profile = analyze(report["books"])
    assert profile["rules"] == {"count": 1, "author": 1, "synopsis": 1, "outlier": 1}
    assert profile["flagged"] == 2
    assert profile["histogram"]["1–10"] == 7
    assert profile["histogram"]["101+"] == 1
    assert profile["by_status"]["Đang ra"]["n"] == 8
    assert analyze(build_report(rows([10] * 6 + [101]), "published")["books"])["rules"]["outlier"] == 0
    html = render_snapshot(report)
    assert html.count("<svg ") == 2
    assert "&lt;script&gt;test&lt;/script&gt;" in html
    assert "<script>" not in html
