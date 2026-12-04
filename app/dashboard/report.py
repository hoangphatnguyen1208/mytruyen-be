from collections import defaultdict
from datetime import datetime, timezone
from statistics import median, quantiles

from sqlalchemy import text


# Count chapters at book grain before attaching descriptive dimensions.
def catalog_query(public_only=False):
    chapter_filter = "WHERE published" if public_only else ""
    book_filter = "WHERE b.published" if public_only else ""
    return text(f"""
    WITH chapter_totals AS (
        SELECT book_id, count(*) AS actual
        FROM chapter {chapter_filter} GROUP BY book_id
    )
    SELECT b.id, b.name, coalesce(s.name, 'Chưa rõ') AS status,
           b.author_id IS NULL AS missing_author,
           trim(coalesce(b.synopsis, '')) = '' AS missing_synopsis,
           b.chapter_count AS recorded, coalesce(c.actual, 0) AS actual
    FROM book b
    LEFT JOIN chapter_totals c ON c.book_id = b.id
    LEFT JOIN book_status s ON s.id = b.status_id
    {book_filter}
    ORDER BY b.id
""")


def build_report(rows, source):
    books = [dict(row) for row in rows]
    groups = defaultdict(list)
    for book in books:
        groups[book["status"]].append(book["actual"])

    fences = {}
    for status, counts in groups.items():
        if len(counts) >= 8:
            q1, _, q3 = quantiles(counts, n=4, method="inclusive")
            spread = 1.5 * (q3 - q1)
            fences[status] = (q1 - spread, q3 + spread)

    for book in books:
        issues = []
        if book.pop("missing_author"):
            issues.append("author")
        if book.pop("missing_synopsis"):
            issues.append("synopsis")
        if book["recorded"] != book["actual"]:
            issues.append("count")
        limits = fences.get(book["status"])
        if limits and not limits[0] <= book["actual"] <= limits[1]:
            issues.append("outlier")
        book["issues"] = issues

    return {
        "source": source,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "books": books,
        "median_chapters": median(b["actual"] for b in books) if books else None,
    }


def demo_report():
    titles = [
        "Mùa gió bấc", "Thành phố dưới mưa", "Đèn ngoài khơi", "Bên kia triền đồi",
        "Người giữ thư", "Vệt nắng cuối sân", "Con đường qua núi", "Hẹn ở bến sông",
        "Quán sách tháng tư", "Tiếng chuông sớm", "Lá thư từ biển", "Mùa trăng cũ",
        "Giấc mơ phương Nam", "Dưới tán bằng lăng", "Người đi tìm sao", "Đảo sương mù",
    ]
    counts = [3, 10, 0, 12, 14, 16, 20, 260, 18, 22, 26, 30, 35, 38, 40, 52]
    return build_report((
        dict(id=i, name=title, status="Đang ra" if i <= 8 else "Hoàn thành",
             actual=count, recorded=count + (2 if i in (2, 9) else 0),
             missing_author=i in (2, 6), missing_synopsis=i in (3, 6, 11))
        for i, (title, count) in enumerate(zip(titles, counts), 1)
    ), "demo")
