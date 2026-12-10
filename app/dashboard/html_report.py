"""Render a standalone Data Platform Auto-EDA report with embedded SVG figures."""

from datetime import datetime, timedelta, timezone
from html import escape
import math

from app.dashboard.eda import QUALITY_RULES, analyze


def fmt(value):
    if value is None:
        return "—"
    return f"{value:,.2f}".rstrip("0").rstrip(".").translate(str.maketrans(".,", ",."))


def bar_chart(title, series, color="#127c76"):
    maximum = max(series.values(), default=0)
    rows = []
    for i, (label, count) in enumerate(series.items()):
        y = 12 + 30 * i
        width = 215 * count / maximum if maximum else 0
        rows.append(
            f'<text x="2" y="{y + 13}">{escape(str(label))}</text>'
            f'<rect x="175" y="{y}" width="{width:.2f}" height="15" rx="3" fill="{color}"/>'
            f'<text x="400" y="{y + 13}">{fmt(count)}</text>'
        )
    height = max(44, 30 * len(rows) + 14)
    return (
        f'<figure><figcaption>{escape(title)}</figcaption>'
        f'<svg role="img" aria-label="{escape(title)}" viewBox="0 0 475 {height}">'
        + "".join(rows)
        + "</svg></figure>"
    )


def drift_chart(title, buckets):
    maximum = max(buckets.values(), default=0)
    rows = []
    for i, (label, count) in enumerate(buckets.items()):
        y = 12 + 30 * i
        width = 215 * count / maximum if maximum else 0
        if label.startswith("0"):
            fill = "#127c76"
        elif label.startswith("-") or label.startswith("≤"):
            fill = "#c8553d"
        else:
            fill = "#d9822b"
        rows.append(
            f'<text x="2" y="{y + 13}">{escape(label)}</text>'
            f'<rect x="175" y="{y}" width="{width:.2f}" height="15" rx="3" fill="{fill}"/>'
            f'<text x="400" y="{y + 13}">{fmt(count)}</text>'
        )
    height = max(44, 30 * len(rows) + 14)
    return (
        f'<figure><figcaption>{escape(title)}</figcaption>'
        f'<svg role="img" aria-label="{escape(title)}" viewBox="0 0 475 {height}">'
        + "".join(rows)
        + "</svg></figure>"
    )


def boxplot_chart(title, by_status):
    groups = [(name, stats) for name, stats in by_status.items() if stats["n"] > 0]
    if not groups:
        return (
            f'<figure><figcaption>{escape(title)}</figcaption>'
            f'<svg role="img" aria-label="{escape(title)}" viewBox="0 0 475 56">'
            f'<text x="8" y="32">Không có dữ liệu phân nhóm.</text></svg></figure>'
        )
    global_max = max(stats["maximum"] for _, stats in groups)
    use_log = global_max >= 50

    def scale(val):
        if global_max <= 0:
            return 150.0
        if use_log:
            ratio = math.log1p(max(0, val)) / math.log1p(global_max)
        else:
            ratio = max(0, val) / global_max
        return 150.0 + 295.0 * ratio

    rows = []
    for i, (name, stats) in enumerate(groups):
        y = 22 + 38 * i
        x_min = scale(stats["minimum"])
        x_q1 = scale(stats["q1"])
        x_med = scale(stats["median"])
        x_q3 = scale(stats["q3"])
        x_max = scale(stats["maximum"])
        box_w = max(2.0, x_q3 - x_q1)
        rows.append(
            f'<text x="2" y="{y + 5}">{escape(name)} (n={stats["n"]})</text>'
            f'<line x1="{x_min:.1f}" y1="{y}" x2="{x_max:.1f}" y2="{y}" stroke="#6c848b" stroke-width="2"/>'
            f'<line x1="{x_min:.1f}" y1="{y - 7}" x2="{x_min:.1f}" y2="{y + 7}" stroke="#6c848b" stroke-width="2"/>'
            f'<line x1="{x_max:.1f}" y1="{y - 7}" x2="{x_max:.1f}" y2="{y + 7}" stroke="#6c848b" stroke-width="2"/>'
            f'<rect x="{x_q1:.1f}" y="{y - 9}" width="{box_w:.1f}" height="18" rx="3" fill="#b7ded9" stroke="#127c76" stroke-width="1.5"/>'
            f'<line x1="{x_med:.1f}" y1="{y - 9}" x2="{x_med:.1f}" y2="{y + 9}" stroke="#0b4f4b" stroke-width="2.5"/>'
        )
    axis_y = 38 * len(groups) + 18
    scale_note = "Thang log(1+x)" if use_log else "Thang tuyến tính"
    rows.append(
        f'<line x1="150" y1="{axis_y}" x2="445" y2="{axis_y}" stroke="#cbd7d8"/>'
        f'<text x="150" y="{axis_y + 16}" font-size="11">0</text>'
        f'<text x="265" y="{axis_y + 16}" font-size="11">{scale_note}</text>'
        f'<text x="445" y="{axis_y + 16}" text-anchor="end" font-size="11">{fmt(global_max)}</text>'
    )
    return (
        f'<figure><figcaption>{escape(title)}</figcaption>'
        f'<svg role="img" aria-label="{escape(title)}" viewBox="0 0 475 {axis_y + 24}">'
        + "".join(rows)
        + "</svg></figure>"
    )


def lorenz_chart(title, concentration):
    def poly(points):
        coords = []
        for x_pct, y_pct in points:
            px = 45.0 + 3.9 * x_pct
            py = 195.0 - 1.7 * y_pct
            coords.append(f"{px:.1f},{py:.1f}")
        return " ".join(coords)

    views = concentration["views"]
    chapters = concentration["chapters"]
    svg = (
        f'<svg role="img" aria-label="{escape(title)}" viewBox="0 0 475 235">'
        f'<rect x="45" y="25" width="390" height="170" fill="#f8fbfb" stroke="#d5e1e2"/>'
        f'<line x1="45" y1="195" x2="435" y2="25" stroke="#9db0b5" stroke-dasharray="4 4"/>'
        f'<polyline fill="none" stroke="#127c76" stroke-width="2.4" points="{poly(chapters["points"])}"/>'
        f'<polyline fill="none" stroke="#c8553d" stroke-width="2.4" points="{poly(views["points"])}"/>'
        f'<text x="45" y="213" font-size="11">0% truyện</text>'
        f'<text x="435" y="213" text-anchor="end" font-size="11">100% truyện</text>'
        f'<text x="40" y="30" text-anchor="end" font-size="11">100%</text>'
        f'<text x="40" y="198" text-anchor="end" font-size="11">0%</text>'
        f'<text x="55" y="45" font-size="12" fill="#c8553d">Lượt xem · Gini={fmt(views["gini"])} (Top 10% = {fmt(views["top10_share"])}%)</text>'
        f'<text x="55" y="63" font-size="12" fill="#127c76">Số chương · Gini={fmt(chapters["gini"])} (Top 10% = {fmt(chapters["top10_share"])}%)</text>'
        f"</svg>"
    )
    return f'<figure><figcaption>{escape(title)}</figcaption>{svg}</figure>'


def cohort_chart(title, cohorts):
    if not cohorts:
        return (
            f'<figure><figcaption>{escape(title)}</figcaption>'
            f'<svg role="img" aria-label="{escape(title)}" viewBox="0 0 475 64">'
            f'<text x="8" y="36">Chưa có mốc thời gian xuất bản/tạo truyện.</text></svg></figure>'
        )
    max_total = max((c["total"] for c in cohorts), default=1)
    n = len(cohorts)
    slot_w = 390.0 / max(1, n)
    bar_w = min(28.0, slot_w * 0.62)
    parts = [
        '<rect x="42" y="20" width="390" height="150" fill="#f8fbfb" stroke="#d5e1e2"/>'
    ]
    line_pts = []
    for i, item in enumerate(cohorts):
        cx = 42.0 + slot_w * (i + 0.5)
        bh = 138.0 * item["total"] / max(1, max_total)
        by = 170.0 - bh
        parts.append(
            f'<rect x="{cx - bar_w / 2:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" rx="3" fill="#6d99a8"/>'
        )
        ly = 170.0 - 1.4 * item["dq_rate"]
        line_pts.append(f"{cx:.1f},{ly:.1f}")
        if n <= 8 or i % 2 == 0 or i == n - 1:
            parts.append(
                f'<text x="{cx:.1f}" y="188" text-anchor="middle" font-size="10">{escape(item["month"][2:])}</text>'
            )
    parts.append(f'<polyline fill="none" stroke="#c8553d" stroke-width="2.2" points="{" ".join(line_pts)}"/>')
    for pt in line_pts:
        px, py = pt.split(",")
        parts.append(f'<circle cx="{px}" cy="{py}" r="3" fill="#c8553d"/>')
    parts.append('<text x="48" y="208" font-size="11" fill="#466e7d">Cột: số truyện nhập mới</text>')
    parts.append('<text x="230" y="208" font-size="11" fill="#c8553d">Đường: tỷ lệ lỗi DQ (%)</text>')
    return (
        f'<figure><figcaption>{escape(title)}</figcaption>'
        f'<svg role="img" aria-label="{escape(title)}" viewBox="0 0 475 220">'
        + "".join(parts)
        + "</svg></figure>"
    )


def render_snapshot(report, *, profile=None):
    books = report["books"]
    profile = profile or analyze(books, now=report["generated_at"])
    summary = profile["chapters"]
    dq = profile["dq"]
    drift = profile["drift"]
    pipeline = report.get("pipeline") or {"available": False}
    when = datetime.fromisoformat(report["generated_at"]).astimezone(
        timezone(timedelta(hours=7))
    ).strftime("%H:%M %d/%m/%Y")

    rule_counts = {QUALITY_RULES[key]: count for key, count in profile["rules"].items()}

    quantile_rows = []
    for name, stats in [("Toàn catalog", summary), *profile["by_status"].items()]:
        cells = "".join(
            f"<td>{fmt(stats[key])}</td>"
            for key in ("n", "minimum", "p10", "q1", "median", "mean", "q3", "p90", "p95", "maximum", "std", "skewness")
        )
        quantile_rows.append(f'<tr><th scope="row">{escape(name)}</th>{cells}</tr>')

    genre_rows = []
    for item in profile["by_genre"]:
        genre_rows.append(
            f'<tr><td>{escape(item["genre"])}</td><td>{fmt(item["books"])}</td>'
            f'<td>{fmt(item["flagged"])}</td><td>{fmt(item["dq_rate"])}%</td>'
            f'<td>{fmt(item["median_chapters"])}</td><td>{fmt(item["total_views"])}</td></tr>'
        )

    examples = sorted(
        (b for b in books if b["issues"]),
        key=lambda b: (-len(b["issues"]), b["id"]),
    )[:20]
    details = []
    for book in examples:
        reasons = ", ".join(QUALITY_RULES[key] for key in book["issues"] if key in QUALITY_RULES)
        delta = int(book["recorded"]) - int(book["actual"])
        delta_str = f"+{fmt(delta)}" if delta > 0 else fmt(delta)
        details.append(
            f'<tr><td>{escape(book["name"])}</td><td>{escape(book["status"])}</td>'
            f'<td>{fmt(book["recorded"])}</td><td>{fmt(book["actual"])}</td>'
            f'<td>{delta_str}</td><td>{escape(reasons)}</td></tr>'
        )

    flagged = profile["flagged"]
    share = fmt(100 * flagged / len(books)) + "%" if books else "—"
    if pipeline.get("available"):
        pipeline_summary = (
            f'pgvector sync: <b>{fmt(pipeline["coverage_pct"])}% coverage</b> · '
            f'Fresh hash: <b>{fmt(pipeline["indexed_fresh"])}/{fmt(pipeline["source_books"])}</b> · '
            f'Stale hash: <b>{fmt(pipeline["indexed_stale"])}</b> · '
            f'Missing: <b>{fmt(pipeline["missing_embedding"])}</b> · '
            f'Outbox backlog: <b>{fmt(pipeline.get("outbox_pending"))}</b>.'
        )
    else:
        pipeline_summary = escape(pipeline.get("reason", "Chưa có dữ liệu đồng bộ pgvector."))

    source_label = "Bộ dữ liệu Demo" if report.get("source") == "demo" else "Catalog đã xuất bản"
    return f"""<!doctype html><html lang="vi"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Báo cáo Data Platform Auto-EDA · MyTruyen</title>
<style>
body{{max-width:1120px;margin:auto;padding:30px 18px;color:#172b35;font:15px/1.55 system-ui,sans-serif}}
h1,h2{{line-height:1.2;color:#123638}}h2{{margin-top:28px;border-bottom:1px solid #dce4e5;padding-bottom:6px}}
.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:16px 0}}
.kpi{{border:1px solid #dce4e5;border-radius:10px;padding:12px 14px;background:#f8fbfb}}
.kpi small{{display:block;color:#556b73}}.kpi b{{font-size:24px;color:#123638}}
figure{{margin:0;border:1px solid #e3ebeb;border-radius:10px;padding:12px;background:#fff}}
figcaption{{font-weight:700;margin-bottom:8px;color:#18383a}}
.plots{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(360px,100%),1fr));gap:18px;margin-top:12px}}
svg{{width:100%}}svg text{{font:12.5px system-ui;fill:#254249}}.scroll{{overflow:auto}}
table{{border-collapse:collapse;width:100%;font-size:13.5px}}th,td{{text-align:left;padding:7px 8px;border-bottom:1px solid #dae3e3}}
thead{{background:#eef6f4}}@media print{{body{{padding:0;font-size:11px}}tr,figure{{break-inside:avoid}}}}
</style>
<main>
<h1>Báo cáo Data Platform Auto-EDA · MyTruyen</h1>
<p>{source_label} · {when} (UTC+7)</p>
<p>Trong <b>{fmt(len(books))} truyện</b> ({fmt(profile["totals"]["chapters"])} chương thực đếm, {fmt(profile["totals"]["views"])} lượt xem),
<b>{fmt(flagged)} truyện ({share})</b> có ít nhất một dấu hiệu cần rà soát. Điểm sức khỏe dữ liệu tổng hợp: <b>{fmt(dq["score"])}/100 (Hạng {dq["grade"]})</b>.</p>
<div class="kpis">
  <div class="kpi"><small>DQ Health Score</small><b>{fmt(dq["score"])} / 100</b></div>
  <div class="kpi"><small>Tổng truyện (Book Grain)</small><b>{fmt(len(books))}</b></div>
  <div class="kpi"><small>Trung vị / P95 chương</small><b>{fmt(summary["median"])} / {fmt(summary["p95"])}</b></div>
  <div class="kpi"><small>Drift MAE / Max lệch</small><b>{fmt(drift["mae"])} / {fmt(drift["max_abs_drift"])}</b></div>
  <div class="kpi"><small>Gini lượt xem</small><b>{fmt(profile["concentration"]["views"]["gini"])}</b></div>
</div>
<p><b>Đồng bộ Pipeline tìm kiếm:</b> {pipeline_summary}</p>

<h2>1. Phân phối, Chất lượng dữ liệu &amp; Đối soát Drift</h2>
<div class="plots">
  {bar_chart("Số truyện theo khoảng chương", profile["histogram"], "#3f6e86")}
  {bar_chart("Số truyện theo quy tắc Data Quality", rule_counts, "#127c76")}
  {drift_chart("Phân phối độ lệch số chương (ghi nhận − thực đếm)", drift["buckets"])}
  {boxplot_chart("Boxplot số chương theo trạng thái (Min · Q1 · Median · Q3 · Max)", profile["by_status"])}
</div>

<h2>2. Tập trung Heavy-Tail &amp; Xu hướng Cohort theo thời gian</h2>
<div class="plots">
  {lorenz_chart("Đường cong Lorenz / Pareto (Lượt xem & Số chương)", profile["concentration"])}
  {cohort_chart("Số truyện nhập mới & tỷ lệ lỗi DQ theo tháng", profile["cohorts"])}
</div>

<h2>3. Thống kê phân vị mở rộng (Quantiles &amp; Moments)</h2>
<div class="scroll"><table><thead><tr>
  <th>Nhóm</th><th>n</th><th>Min</th><th>P10</th><th>Q1</th><th>Trung vị</th><th>Trung bình</th>
  <th>Q3</th><th>P90</th><th>P95</th><th>Max</th><th>Std</th><th>Skewness</th>
</tr></thead><tbody>{''.join(quantile_rows)}</tbody></table></div>

<h2>4. Chất lượng dữ liệu theo chiều Thể loại (M:N Dimension Slice)</h2>
<div class="scroll"><table><thead><tr>
  <th>Thể loại</th><th>Số truyện</th><th>Truyện lỗi</th><th>Tỷ lệ lỗi</th><th>Trung vị chương</th><th>Tổng lượt xem</th>
</tr></thead><tbody>{''.join(genre_rows) or '<tr><td colspan="6">Không có dữ liệu thể loại.</td></tr>'}</tbody></table></div>

<h2>5. Danh sách truyện cần rà soát (Top 20)</h2>
<div class="scroll"><table><thead><tr>
  <th>Truyện</th><th>Trạng thái</th><th>Ghi nhận</th><th>Thực đếm</th><th>Chênh lệch</th><th>Dấu hiệu</th>
</tr></thead><tbody>{''.join(details) or '<tr><td colspan="6">Không có truyện cần rà soát.</td></tr>'}</tbody></table></div>

<h2>6. Ghi chú kiến trúc &amp; phương pháp</h2>
<p>Đơn vị quan sát gốc (grain) là 1 truyện. Các bảng con (<code>chapter</code>, <code>chapter_content</code>, <code>book_genre_link</code>, <code>book_tag_link</code>) được gom nhóm trước bằng CTE ở mức <code>book_id</code>; quan hệ N-N với thể loại được truy vấn tách biệt để tránh fan-out khi đếm chương hoặc lượt xem.
Tukey IQR đánh dấu ngoại lệ ngoài [Q1 − 1,5 × IQR; Q3 + 1,5 × IQR] trên nhóm cùng trạng thái có n ≥ 8.
Đồng bộ vector đối chiếu trực tiếp <code>mytruyen_search.source_books</code> với <code>mytruyen_search.book_embedding.content_hash = md5(document)</code> và tồn đọng bảng <code>embedding_outbox</code>.</p>
</main></html>"""
