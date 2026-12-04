"""Render a standalone report with embedded SVG figures and no external assets."""

from datetime import datetime, timedelta, timezone
from html import escape

from app.dashboard.eda import QUALITY_RULES, analyze


def fmt(value):
    if value is None:
        return "—"
    return f"{value:,.2f}".rstrip("0").rstrip(".").translate(str.maketrans(".,", ",."))


def chart(title, series):
    maximum = max(series.values(), default=0)
    rows = []
    for i, (label, count) in enumerate(series.items()):
        y = 12 + 32 * i
        width = 230 * count / maximum if maximum else 0
        rows.append(f'<text x="2" y="{y + 13}">{escape(label)}</text>'
                    f'<rect x="155" y="{y}" width="{width:.2f}" height="15" rx="3"/>'
                    f'<text x="400" y="{y + 13}">{fmt(count)}</text>')
    return (f'<figure><figcaption>{escape(title)}</figcaption><svg role="img" '
            f'aria-label="{escape(title)}" viewBox="0 0 475 {32 * len(rows) + 14}">'
            + "".join(rows) + "</svg></figure>")


def render_snapshot(report):
    books = report["books"]
    profile = analyze(books)
    summary = profile["chapters"]
    when = datetime.fromisoformat(report["generated_at"]).astimezone(
        timezone(timedelta(hours=7))).strftime("%H:%M %d/%m/%Y")
    rule_counts = {QUALITY_RULES[key]: count for key, count in profile["rules"].items()}
    table = []
    for name, stats in [("Toàn catalog", summary), *profile["by_status"].items()]:
        cells = "".join(f"<td>{fmt(stats[key])}</td>" for key in
                        ("n", "minimum", "q1", "median", "mean", "q3", "maximum", "std"))
        table.append(f'<tr><th scope="row">{escape(name)}</th>{cells}</tr>')
    examples = sorted((b for b in books if b["issues"]),
                      key=lambda b: (-len(b["issues"]), b["id"]))[:20]
    details = []
    for book in examples:
        reasons = ", ".join(QUALITY_RULES[key] for key in book["issues"])
        details.append(f'<tr><td>{escape(book["name"])}</td><td>{escape(book["status"])}</td>'
                       f'<td>{fmt(book["recorded"])}</td><td>{fmt(book["actual"])}</td>'
                       f'<td>{reasons}</td></tr>')
    flagged = profile["flagged"]
    share = fmt(100 * flagged / len(books)) + "%" if books else "—"
    return f"""<!doctype html><html lang="vi"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Báo cáo Auto-EDA · MyTruyen</title>
<style>body{{max-width:1050px;margin:auto;padding:30px 18px;color:#18383a;font:16px/1.55 system-ui,sans-serif}}
h1,h2{{line-height:1.2}}h2{{margin-top:30px}}figure{{margin:0}}figcaption{{font-weight:bold}}
.plots{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(320px,100%),1fr));gap:24px}}
svg{{width:100%;fill:#127c76}}svg text{{font:14px system-ui;fill:#254249}}.scroll{{overflow:auto}}
table{{border-collapse:collapse;width:100%}}th,td{{text-align:left;padding:7px;border-bottom:1px solid #dae3e3}}
thead{{background:#eef6f4}}@media print{{body{{padding:0;font-size:11px}}tr,figure{{break-inside:avoid}}}}</style>
<main><h1>Báo cáo Auto-EDA catalog MyTruyen</h1><p>Catalog đã xuất bản · {when} (UTC+7)</p>
<p>Trong <b>{fmt(len(books))} truyện</b>, {fmt(flagged)} truyện ({share}) có ít nhất một dấu hiệu cần rà soát.
Mỗi truyện được tính một lần ở tổng này và có thể xuất hiện ở nhiều quy tắc.</p>
<h2>Phân phối và chất lượng dữ liệu</h2><div class="plots">
{chart("Số truyện theo khoảng chương", profile["histogram"])}
{chart("Số truyện theo dấu hiệu cần rà soát", rule_counts)}</div>
<h2>Thống kê mô tả số chương đã xuất bản</h2><div class="scroll"><table><thead><tr>
<th>Trạng thái</th><th>Số truyện</th><th>Min</th><th>Q1</th><th>Trung vị</th><th>Trung bình</th>
<th>Q3</th><th>Max</th><th>Độ lệch chuẩn</th></tr></thead><tbody>{''.join(table)}</tbody></table></div>
<h2>Truyện cần rà soát</h2><p>Tối đa 20 truyện có nhiều dấu hiệu nhất. Các truyện bằng điểm được xếp theo ID.</p>
<div class="scroll"><table><thead><tr><th>Truyện</th><th>Trạng thái</th><th>Chương ghi nhận</th>
<th>Chương công khai thực đếm</th><th>Dấu hiệu</th></tr></thead><tbody>
{''.join(details) or '<tr><td colspan="5">Không có truyện cần rà soát.</td></tr>'}</tbody></table></div>
<h2>Cách đọc kết quả</h2><p>Đơn vị quan sát là một truyện đã xuất bản. SQL đếm chương công khai theo ID truyện.
Số chương ghi nhận có thể khác phạm vi này, nên chênh lệch cần được kiểm tra. Quy tắc metadata kiểm tra tác giả trống và mô tả trống.
Độ lệch chuẩn tính trên toàn bộ tập đang xét. Tukey IQR đánh dấu số chương ngoài [Q1 − 1,5 × IQR; Q3 + 1,5 × IQR]
trong nhóm cùng trạng thái có ít nhất 8 truyện. Một tựa dài hợp lệ vẫn có thể được đánh dấu.</p></main></html>"""
