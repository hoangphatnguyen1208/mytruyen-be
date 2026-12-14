import pytest

from app.dashboard import eda
from app.dashboard.eda import analyze, describe, lorenz_and_gini, spearman_corr
from app.dashboard.html_report import render_snapshot
from app.dashboard.report import build_report, demo_report


def rows(counts):
    return [
        dict(
            id=i,
            name="<script>test</script>",
            status="Đang ra",
            actual=n,
            recorded=n + int(i == 0),
            missing_author=i == 0,
            missing_synopsis=i == 0,
        )
        for i, n in enumerate(counts)
    ]


def test_descriptive_statistics_and_empty_groups():
    profile = describe([0, 2, 4, 6])
    assert profile["n"] == 4
    assert profile["minimum"] == 0
    assert profile["p10"] == pytest.approx(0.6)
    assert profile["q1"] == 1.5
    assert profile["median"] == 3
    assert profile["mean"] == 3
    assert profile["q3"] == 4.5
    assert profile["p90"] == pytest.approx(5.4)
    assert profile["p95"] == pytest.approx(5.7)
    assert profile["maximum"] == 6
    assert profile["iqr"] == 3.0
    assert profile["skewness"] == 0.0
    assert profile["std"] == pytest.approx(5 ** 0.5)

    assert describe([7])["std"] == 0
    assert describe([])["median"] is None
    assert "Không có truyện cần rà soát" in render_snapshot(build_report([], "published"))


def test_outlier_group_threshold_and_quality_overlap():
    report = build_report(rows([10] * 7 + [101]), "published")
    profile = analyze(report["books"])
    assert profile["rules"] == {
        "author": 1,
        "synopsis": 1,
        "genre": 0,
        "count": 1,
        "word_drift": 0,
        "index_gap": 0,
        "zero_chapters": 0,
        "outlier": 1,
    }
    assert profile["flagged"] == 2
    assert profile["histogram"]["1–10"] == 7
    assert profile["histogram"]["101+"] == 1
    assert profile["by_status"]["Đang ra"]["n"] == 8
    assert analyze(build_report(rows([10] * 6 + [101]), "published")["books"])["rules"]["outlier"] == 0

    # Co-occurrence matrix symmetry and overlap check (book 0 has author + synopsis + count)
    cooc = profile["cooccurrence"]
    idx_author = cooc["keys"].index("author")
    idx_count = cooc["keys"].index("count")
    assert cooc["matrix"][idx_author][idx_count] == 1
    assert cooc["matrix"][idx_count][idx_author] == 1

    html = render_snapshot(report)
    assert html.count("<svg ") == 6
    assert "&lt;script&gt;test&lt;/script&gt;" in html
    assert "<script>" not in html


def test_lorenz_gini_and_spearman_correlation():
    equal = lorenz_and_gini([10, 10, 10, 10])
    assert equal["gini"] == pytest.approx(0.0)
    skewed = lorenz_and_gini([0, 0, 0, 0, 0, 0, 0, 0, 0, 100])
    assert skewed["gini"] == pytest.approx(0.9)
    assert skewed["top10_share"] == pytest.approx(100.0)
    assert skewed["points"][0] == [0, 0.0]
    assert skewed["points"][-1] == [100, 100.0]

    assert spearman_corr([1, 2, 3, 4, 5], [10, 20, 30, 40, 50]) == pytest.approx(1.0)
    assert spearman_corr([1, 2, 3, 4, 5], [50, 40, 30, 20, 10]) == pytest.approx(-1.0)
    assert spearman_corr([1, 2], [3, 4]) is None


def test_demo_data_platform_metrics_and_cohorts():
    report = demo_report()
    profile = analyze(report["books"], now=report["generated_at"])
    assert 0 < profile["dq"]["score"] < 100
    assert set(profile["dq"]["dimensions"]) == {"completeness", "consistency", "integrity", "validity"}
    assert profile["drift"]["over_recorded"] > 0
    assert profile["drift"]["under_recorded"] > 0
    assert profile["drift"]["exact"] > 0
    assert len(profile["cohorts"]) >= 6
    assert len(profile["by_genre"]) >= 6
    assert profile["freshness"]["ongoing_total"] > 0
    assert profile["freshness"]["ongoing_stale_30d"] > 0
    assert profile["scatter"]["spearman_chapters_views"] > 0.7


def test_missing_chapter_texts_lower_the_score_only_when_enabled(monkeypatch):
    books = demo_report()["books"]
    stored = [{**book, "missing_content_chapters": 0} for book in books]
    missing = [{**book, "missing_content_chapters": book["actual"]} for book in books]
    assert analyze(missing)["dq"] == analyze(stored)["dq"]

    monkeypatch.setattr(eda, "SCORE_CHAPTER_CONTENT", True)
    assert analyze(missing)["dq"]["score"] < analyze(stored)["dq"]["score"]


def test_paging_uses_full_catalog_for_statistics_and_supports_genre_search():
    from app.dashboard.snapshot import build_snapshot

    records = rows(range(41))
    genre_map = {}
    for record in records:
        record["missing_author"] = True
        record["status"] = "A" if record["id"] < 31 else "B"
        genre_map[record["id"]] = ["Tiên Hiệp"] if record["id"] % 2 == 0 else ["Đô Thị"]
    snapshot = build_snapshot(records, genre_map=genre_map)

    first = snapshot.view("", "", 1)
    second = snapshot.view("", "", 2)
    assert first["summary"]["total"] == 41
    assert first["summary"]["median"] == 20
    assert first["total_matches"] == 41
    assert [b["id"] for b in second["books"]] == list(range(15, 30))

    filtered = snapshot.view("A", "synopsis", 5)
    assert filtered["summary"]["total"] == 31
    assert filtered["total_matches"] == filtered["page"] == 1
    assert filtered["books"][0]["id"] == 0

    genre_view = snapshot.view(genre="Tiên Hiệp")
    assert genre_view["summary"]["total"] == 21
    assert genre_view["total_matches"] == 21
