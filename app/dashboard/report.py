"""Grain-safe catalog queries, DQ rule evaluation, and downstream pipeline checks."""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import logging
from statistics import median, quantiles
from time import perf_counter

from sqlalchemy import text

logger = logging.getLogger(__name__)


# Pre-aggregate child tables to book grain before joining dimensions so M:N links never fan out.
def catalog_query(public_only=False):
    chapter_filter = "WHERE c.published" if public_only else ""
    book_filter = "WHERE b.published" if public_only else ""
    return text(f"""
    WITH chapter_totals AS (
        SELECT
            c.book_id,
            count(*) AS actual,
            coalesce(sum(c.word_count), 0) AS actual_words,
            coalesce(min(c."index"), 0) AS min_chapter_index,
            coalesce(max(c."index"), 0) AS max_chapter_index,
            sum(CASE WHEN cc.id IS NULL THEN 1 ELSE 0 END) AS missing_content_chapters
        FROM chapter c
        LEFT JOIN chapter_content cc ON cc.chapter_id = c.id
        {chapter_filter}
        GROUP BY c.book_id
    ),
    genre_totals AS (
        SELECT bg.book_id, count(*) AS genre_count
        FROM book_genre_link bg
        GROUP BY bg.book_id
    ),
    tag_totals AS (
        SELECT bt.book_id, count(*) AS tag_count
        FROM book_tag_link bt
        GROUP BY bt.book_id
    )
    SELECT
        b.id,
        b.name,
        coalesce(s.name, 'Chưa rõ') AS status,
        b.author_id IS NULL AS missing_author,
        trim(coalesce(b.synopsis, '')) = '' AS missing_synopsis,
        b.chapter_count AS recorded,
        coalesce(c.actual, 0) AS actual,
        b.word_count AS recorded_words,
        coalesce(c.actual_words, 0) AS actual_words,
        coalesce(c.min_chapter_index, 0) AS min_chapter_index,
        coalesce(c.max_chapter_index, 0) AS max_chapter_index,
        coalesce(c.missing_content_chapters, 0) AS missing_content_chapters,
        coalesce(g.genre_count, 0) AS genre_count,
        coalesce(t.tag_count, 0) AS tag_count,
        b.view_count,
        b.bookmark_count,
        b.review_count,
        b.average_rating,
        b.chapter_per_week,
        b.published,
        b.created_at,
        b.published_at,
        b.new_chap_at,
        b.updated_at
    FROM book b
    LEFT JOIN chapter_totals c ON c.book_id = b.id
    LEFT JOIN genre_totals g ON g.book_id = b.id
    LEFT JOIN tag_totals t ON t.book_id = b.id
    LEFT JOIN book_status s ON s.id = b.status_id
    {book_filter}
    ORDER BY b.id
""")


# Separate bridge-table query keeps (book_id, genre_id) isolated from book-grain metrics.
def genre_links_query(public_only=False):
    book_filter = "WHERE b.published" if public_only else ""
    return text(f"""
    SELECT bg.book_id, g.name AS genre
    FROM book_genre_link bg
    JOIN genre g ON g.id = bg.genre_id
    JOIN book b ON b.id = bg.book_id
    {book_filter}
    ORDER BY bg.book_id, g.name
""")


async def fetch_pipeline_health(session):
    """Inspect downstream PostgreSQL -> pgvector embedding sync and outbox backlog."""
    bind = session.get_bind()
    if bind is None or bind.dialect.name != "postgresql":
        return {
            "available": False,
            "reason": "Chỉ khả dụng trên PostgreSQL có schema mytruyen_search.",
        }
    try:
        reg = (await session.execute(text("""
            SELECT
                to_regclass('mytruyen_search.source_books') IS NOT NULL AS has_source,
                to_regclass('mytruyen_search.book_embedding') IS NOT NULL AS has_embedding,
                to_regclass('mytruyen_search.embedding_outbox') IS NOT NULL AS has_outbox
        """))).mappings().one()
        if not (reg["has_source"] and reg["has_embedding"]):
            return {
                "available": False,
                "reason": "Chưa khởi tạo schema mytruyen_search trên cơ sở dữ liệu.",
            }
        sync = (await session.execute(text("""
            SELECT
                count(*) AS source_books,
                count(*) FILTER (
                    WHERE e.book_id IS NOT NULL AND e.content_hash = md5(s.document)
                ) AS indexed_fresh,
                count(*) FILTER (
                    WHERE e.book_id IS NOT NULL AND e.content_hash IS DISTINCT FROM md5(s.document)
                ) AS indexed_stale,
                count(*) FILTER (WHERE e.book_id IS NULL) AS missing_embedding
            FROM mytruyen_search.source_books s
            LEFT JOIN mytruyen_search.book_embedding e ON e.book_id = s.id
        """))).mappings().one()
        orphans = (await session.execute(text("""
            SELECT count(*)
            FROM mytruyen_search.book_embedding e
            WHERE NOT EXISTS (
                SELECT 1 FROM mytruyen_search.source_books s WHERE s.id = e.book_id
            )
        """))).scalar_one()
        outbox_pending = None
        if reg["has_outbox"]:
            outbox_pending = (await session.execute(
                text("SELECT count(*) FROM mytruyen_search.embedding_outbox")
            )).scalar_one()
        source_books = int(sync["source_books"] or 0)
        indexed_fresh = int(sync["indexed_fresh"] or 0)
        indexed_stale = int(sync["indexed_stale"] or 0)
        missing_embedding = int(sync["missing_embedding"] or 0)
        coverage_pct = round(100.0 * (indexed_fresh + indexed_stale) / source_books, 1) if source_books else 100.0
        fresh_pct = round(100.0 * indexed_fresh / source_books, 1) if source_books else 100.0
        return {
            "available": True,
            "source_books": source_books,
            "indexed_fresh": indexed_fresh,
            "indexed_stale": indexed_stale,
            "missing_embedding": missing_embedding,
            "orphan_embeddings": int(orphans or 0),
            "outbox_pending": int(outbox_pending) if outbox_pending is not None else None,
            "coverage_pct": coverage_pct,
            "fresh_pct": fresh_pct,
        }
    except Exception:
        logger.warning("Could not query mytruyen_search pipeline health", exc_info=True)
        return {
            "available": False,
            "reason": "Không thể truy vấn bảng đồng bộ vector mytruyen_search.",
        }


async def fetch_catalog_data(session, public_only=False):
    started = perf_counter()
    rows = (await session.execute(catalog_query(public_only=public_only))).mappings().all()
    genre_rows = (await session.execute(genre_links_query(public_only=public_only))).mappings().all()
    genre_map = defaultdict(list)
    for item in genre_rows:
        genre_map[item["book_id"]].append(item["genre"])
    pipeline = await fetch_pipeline_health(session)
    query_ms = round((perf_counter() - started) * 1000, 2)
    return rows, dict(genre_map), pipeline, query_ms


def _iso_or_none(value):
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.isoformat()
    return str(value)


def build_report(rows, source, *, genre_map=None, pipeline=None, query_ms=None, generated_at=None):
    genre_map = genre_map or {}
    books = []
    for raw in rows:
        book = dict(raw)
        book_id = book["id"]
        if "genres" not in book:
            book["genres"] = list(genre_map.get(book_id, ()))
        for ts_field in ("created_at", "published_at", "new_chap_at", "updated_at"):
            if ts_field in book:
                book[ts_field] = _iso_or_none(book[ts_field])
        books.append(book)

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
        if book.pop("missing_author", False):
            issues.append("author")
        if book.pop("missing_synopsis", False):
            issues.append("synopsis")
        if "genre_count" in book:
            genre_count = int(book["genre_count"] or 0)
            if genre_count == 0 and not book["genres"]:
                issues.append("genre")
        if book["recorded"] != book["actual"]:
            issues.append("count")
        if "recorded_words" in book and "actual_words" in book:
            recorded_words = int(book["recorded_words"] or 0)
            actual_words = int(book["actual_words"] or 0)
            if recorded_words != actual_words:
                issues.append("word_drift")
        if "max_chapter_index" in book and "min_chapter_index" in book:
            actual = int(book["actual"] or 0)
            min_idx = int(book["min_chapter_index"] or 0)
            max_idx = int(book["max_chapter_index"] or 0)
            if actual > 0 and (min_idx < 1 or (max_idx - min_idx + 1) != actual):
                issues.append("index_gap")
        if book.get("published") and int(book["actual"] or 0) == 0:
            issues.append("zero_chapters")
        limits = fences.get(book["status"])
        if limits and not limits[0] <= book["actual"] <= limits[1]:
            issues.append("outlier")
        book["chapter_drift"] = int(book["recorded"]) - int(book["actual"])
        book["issues"] = issues

    return {
        "source": source,
        "generated_at": generated_at or datetime.now(timezone.utc).isoformat(),
        "books": books,
        "median_chapters": median(b["actual"] for b in books) if books else None,
        "pipeline": pipeline or {
            "available": False,
            "reason": "Chưa có số liệu đồng bộ vector trong snapshot này.",
        },
        "telemetry": {
            "query_ms": query_ms,
        },
    }


def demo_report():
    """Deterministic multi-genre, multi-cohort catalog snapshot for offline interviews."""
    now = datetime(2026, 12, 10, 4, 0, 0, tzinfo=timezone.utc)
    specs = [
        # (title, status, actual, recorded, genres, views, bookmarks, rating, words_per_ch,
        #  word_drift_ch, index_gap, missing_author, missing_synopsis, missing_content,
        #  created_days_ago, updated_days_ago)
        ("Phàm Nhân Tu Tiên Ký", "Hoàn thành", 420, 420, ["Tiên Hiệp", "Huyền Huyễn"], 985000, 42100, 4.9, 2450, 0, 0, False, False, 0, 210, 45),
        ("Đấu Phá Tinh Hà", "Hoàn thành", 185, 185, ["Huyền Huyễn", "Khoa Huyễn"], 612000, 27800, 4.7, 2300, 0, 0, False, False, 0, 200, 62),
        ("Mùa Gió Bấc", "Đang ra", 14, 14, ["Đô Thị"], 18400, 920, 4.3, 1950, 0, 0, False, False, 0, 195, 2),
        ("Thành Phố Dưới Mưa", "Đang ra", 22, 25, ["Đô Thị", "Ngôn Tình"], 34200, 1850, 4.4, 2100, 3, 2, True, False, 1, 188, 5),
        ("Đèn Ngoài Khơi", "Đang ra", 0, 0, ["Huyền Huyễn"], 1200, 85, 0.0, 0, 0, 0, False, True, 0, 180, 110),
        ("Bên Kia Triền Đồi", "Đang ra", 18, 18, ["Ngôn Tình"], 26500, 1400, 4.5, 1850, 0, 0, False, False, 0, 175, 4),
        ("Người Giữ Thư Cổ", "Đang ra", 28, 28, ["Lịch Sử"], 41800, 2100, 4.6, 2600, 0, 0, False, False, 0, 170, 6),
        ("Vệt Nắng Cuối Sân", "Đang ra", 16, 12, [], 9800, 420, 4.1, 1700, -4, 0, True, True, 2, 162, 54),
        ("Con Đường Qua Núi", "Đang ra", 34, 34, ["Tiên Hiệp"], 72400, 3900, 4.6, 2250, 0, 0, False, False, 0, 155, 3),
        ("Hẹn Ở Bến Sông", "Đang ra", 295, 295, ["Tiên Hiệp", "Lịch Sử"], 490000, 21500, 4.8, 2400, 0, 0, False, False, 0, 150, 1),
        ("Quán Sách Tháng Tư", "Hoàn thành", 46, 48, ["Đô Thị"], 64300, 3200, 4.5, 2000, 2, 0, False, False, 0, 145, 95),
        ("Tiếng Chuông Sớm", "Hoàn thành", 58, 58, ["Lịch Sử", "Huyền Huyễn"], 88500, 4400, 4.7, 2550, 0, 0, False, False, 0, 140, 82),
        ("Lá Thư Từ Biển", "Hoàn thành", 42, 42, ["Ngôn Tình"], 53200, 2800, 4.4, 1900, 0, 0, False, True, 0, 134, 70),
        ("Mùa Trăng Cũ", "Hoàn thành", 64, 64, ["Tiên Hiệp"], 115000, 5600, 4.7, 2350, 0, 0, False, False, 0, 128, 65),
        ("Giấc Mơ Phương Nam", "Hoàn thành", 72, 72, ["Đô Thị", "Lịch Sử"], 134000, 6200, 4.6, 2150, 0, 0, False, False, 0, 122, 48),
        ("Dưới Tán Bằng Lăng", "Hoàn thành", 54, 54, ["Ngôn Tình"], 79100, 4100, 4.5, 1800, 0, 0, False, False, 0, 118, 41),
        ("Người Đi Tìm Sao", "Hoàn thành", 86, 86, ["Khoa Huyễn"], 162000, 7900, 4.8, 2700, 0, 0, False, False, 0, 112, 36),
        ("Đảo Sương Mù", "Hoàn thành", 94, 94, ["Huyền Huyễn", "Khoa Huyễn"], 214000, 9800, 4.7, 2500, 0, 0, False, False, 0, 106, 29),
        ("Kiếm Vực Trùng Sinh", "Đang ra", 44, 44, ["Tiên Hiệp"], 128000, 6400, 4.6, 2300, 0, 0, False, False, 0, 98, 2),
        ("Bắc Cảnh Phong Vân", "Đang ra", 38, 45, ["Lịch Sử"], 58900, 2950, 4.4, 2400, 7, 3, False, False, 2, 92, 38),
        ("Học Viện Ma Đạo", "Đang ra", 52, 52, ["Huyền Huyễn"], 149000, 7200, 4.6, 2150, 0, 0, False, False, 0, 88, 3),
        ("Lữ Khách Không Gian", "Đang ra", 31, 31, ["Khoa Huyễn"], 83600, 4050, 4.5, 2650, 0, 0, False, False, 0, 84, 7),
        ("Khúc Ca Thành Cổ", "Tạm dừng", 19, 24, ["Lịch Sử"], 14500, 610, 4.0, 2200, 5, 2, True, False, 3, 81, 98),
        ("Góc Phố Không Đèn", "Tạm dừng", 12, 12, [], 6400, 290, 3.8, 1750, 0, 0, False, True, 0, 78, 125),
        ("Mật Mã Thời Gian", "Đang ra", 27, 27, ["Khoa Huyễn", "Đô Thị"], 68400, 3300, 4.5, 2450, 0, 0, False, False, 0, 74, 5),
        ("Vạn Cổ Trường Ca", "Hoàn thành", 112, 112, ["Tiên Hiệp", "Huyền Huyễn"], 325000, 14900, 4.8, 2500, 0, 0, False, False, 0, 69, 25),
        ("Bí Ẩn Thư Viện Xanh", "Đang ra", 24, 24, ["Đô Thị", "Khoa Huyễn"], 45200, 2250, 4.4, 2050, 0, 0, False, False, 0, 63, 4),
        ("Sương Khói Trường An", "Đang ra", 49, 49, ["Lịch Sử", "Ngôn Tình"], 97300, 5100, 4.7, 2350, 0, 0, False, False, 0, 58, 6),
        ("Cơ Giáp Biên Cương", "Đang ra", 36, 30, ["Khoa Huyễn"], 74200, 3600, 4.5, 2800, -6, 0, False, False, 0, 53, 19),
        ("Nhật Ký Tiệm Trà", "Hoàn thành", 32, 32, ["Đô Thị", "Ngôn Tình"], 51800, 2700, 4.5, 1850, 0, 0, False, False, 0, 47, 22),
        ("Thái Cổ Long Hồn", "Đang ra", 68, 68, ["Tiên Hiệp", "Huyền Huyễn"], 248000, 11800, 4.7, 2400, 0, 0, False, False, 0, 42, 1),
        ("Vương Triều Thất Lạc", "Tạm dừng", 0, 4, ["Lịch Sử"], 2100, 95, 0.0, 0, 4, 0, True, True, 0, 39, 132),
        ("Ký Ức Mùa Hạ", "Hoàn thành", 40, 40, ["Ngôn Tình"], 62900, 3400, 4.6, 1950, 0, 0, False, False, 0, 34, 18),
        ("Hành Tinh Trôi Dạt", "Đang ra", 29, 29, ["Khoa Huyễn"], 71000, 3550, 4.6, 2600, 0, 0, False, False, 0, 28, 3),
        ("Thương Nhân Đế Đô", "Đang ra", 41, 41, ["Lịch Sử", "Đô Thị"], 89400, 4300, 4.5, 2200, 0, 0, False, False, 0, 24, 4),
        ("Bóng Tối Tháp Ngà", "Đang ra", 15, 19, ["Huyền Huyễn"], 21300, 1050, 4.2, 2000, 4, 1, False, False, 1, 19, 44),
        ("Linh Dược Sư Tập Sự", "Đang ra", 33, 33, ["Tiên Hiệp"], 94600, 4800, 4.6, 2250, 0, 0, False, False, 0, 15, 2),
        ("Hợp Đồng Ánh Sao", "Đang ra", 21, 21, ["Đô Thị", "Ngôn Tình"], 48700, 2600, 4.4, 1900, 0, 0, False, False, 0, 11, 1),
        ("Vùng Đất Lặng Im", "Đang ra", 9, 9, [], 7200, 310, 4.0, 1800, 0, 0, False, False, 0, 7, 12),
        ("Biên Niên Sử Tinh Vân", "Hoàn thành", 78, 78, ["Khoa Huyễn", "Huyền Huyễn"], 189000, 8900, 4.8, 2650, 0, 0, False, False, 0, 4, 4),
    ]
    rows = []
    genre_map = {}
    for idx, spec in enumerate(specs, 1):
        (
            title, status, actual, recorded, genres, views, bookmarks, rating,
            words_per_ch, word_drift_ch, index_gap, missing_author, missing_synopsis,
            missing_content, created_days_ago, updated_days_ago,
        ) = spec
        actual_words = actual * words_per_ch
        recorded_words = max(0, actual_words + word_drift_ch * max(words_per_ch, 1500))
        created_dt = now - timedelta(days=created_days_ago)
        updated_dt = now - timedelta(days=updated_days_ago)
        genre_map[idx] = list(genres)
        rows.append(dict(
            id=idx,
            name=title,
            status=status,
            actual=actual,
            recorded=recorded,
            recorded_words=recorded_words,
            actual_words=actual_words,
            min_chapter_index=1 if actual > 0 else 0,
            max_chapter_index=(actual + index_gap) if actual > 0 else 0,
            missing_content_chapters=missing_content,
            genre_count=len(genres),
            tag_count=max(1, len(genres) + 1),
            view_count=views,
            bookmark_count=bookmarks,
            review_count=max(0, bookmarks // 120),
            average_rating=rating,
            chapter_per_week=7 if status == "Đang ra" and updated_days_ago <= 14 else 0,
            published=True,
            missing_author=missing_author,
            missing_synopsis=missing_synopsis,
            created_at=created_dt,
            published_at=created_dt,
            new_chap_at=updated_dt,
            updated_at=updated_dt,
        ))
    demo_pipeline = {
        "available": True,
        "source_books": len(rows),
        "indexed_fresh": 35,
        "indexed_stale": 3,
        "missing_embedding": 2,
        "orphan_embeddings": 1,
        "outbox_pending": 4,
        "coverage_pct": 95.0,
        "fresh_pct": 87.5,
    }
    return build_report(
        rows,
        "demo",
        genre_map=genre_map,
        pipeline=demo_pipeline,
        query_ms=14.6,
        generated_at=now.isoformat(),
    )
