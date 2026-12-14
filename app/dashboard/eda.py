"""Descriptive statistics, DQ profiling, and heavy-tail analysis over book-grain snapshots."""

from bisect import bisect_left
from collections import Counter, defaultdict
from datetime import datetime, timezone
import math
from statistics import fmean, median, pstdev, quantiles


QUALITY_RULES = {
    "author": "Thiếu tác giả",
    "synopsis": "Thiếu mô tả",
    "genre": "Thiếu thể loại",
    "count": "Lệch số chương",
    "word_drift": "Lệch số từ",
    "index_gap": "Đứt quãng thứ tự chương",
    "zero_chapters": "Xuất bản 0 chương",
    "outlier": "Ngoại lệ thống kê",
}

RULE_DIMENSIONS = {
    "completeness": ("Độ đầy đủ", ("author", "synopsis", "genre"), 0.30),
    "consistency": ("Tính nhất quán", ("count", "word_drift"), 0.30),
    "integrity": ("Tính toàn vẹn", ("index_gap",), 0.20),
    "validity": ("Tính hợp lệ", ("zero_chapters", "outlier"), 0.20),
}

# Off while no chapter text is stored: every chapter would count as missing and only lower the score.
# Set to True once texts are loaded; the score and the dashboard card use it again.
SCORE_CHAPTER_CONTENT = False

ONGOING_STATUSES = {"đang ra", "ongoing", "đang cập nhật"}
DRIFT_BUCKETS = ("≤ -11", "-10..-2", "-1", "0 (Khớp)", "+1", "+2..+10", "≥ +11")
FRESHNESS_BUCKETS = ("≤ 7 ngày", "8–30 ngày", "31–90 ngày", "> 90 ngày", "Không rõ")


def _percentile(sorted_values, p):
    n = len(sorted_values)
    if n == 0:
        return None
    if n == 1:
        return float(sorted_values[0])
    pos = (n - 1) * p
    lo = int(pos)
    hi = min(lo + 1, n - 1)
    frac = pos - lo
    return sorted_values[lo] + frac * (sorted_values[hi] - sorted_values[lo])


def describe(values):
    if not values:
        return dict(
            n=0, minimum=None, p10=None, q1=None, median=None, mean=None,
            q3=None, p90=None, p95=None, p99=None, maximum=None,
            std=None, iqr=None, skewness=None, cv=None,
        )
    ordered = sorted(values)
    quartiles = (
        quantiles(ordered, n=4, method="inclusive")
        if len(ordered) > 1 else [ordered[0]] * 3
    )
    avg = fmean(ordered)
    std = pstdev(ordered)
    skewness = (
        sum(((v - avg) / std) ** 3 for v in ordered) / len(ordered)
        if std > 0 else 0.0
    )
    cv = (std / avg) if avg > 0 else None
    return dict(
        n=len(ordered),
        minimum=ordered[0],
        p10=round(_percentile(ordered, 0.10), 2),
        q1=quartiles[0],
        median=median(ordered),
        mean=avg,
        q3=quartiles[2],
        p90=round(_percentile(ordered, 0.90), 2),
        p95=round(_percentile(ordered, 0.95), 2),
        p99=round(_percentile(ordered, 0.99), 2),
        maximum=ordered[-1],
        std=std,
        iqr=quartiles[2] - quartiles[0],
        skewness=round(skewness, 2),
        cv=round(cv, 2) if cv is not None else None,
    )


def _rank(values):
    indexed = sorted(enumerate(values), key=lambda item: item[1])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(indexed):
        j = i
        while j + 1 < len(indexed) and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg_rank = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[indexed[k][0]] = avg_rank
        i = j + 1
    return ranks


def spearman_corr(xs, ys):
    n = len(xs)
    if n < 3 or len(ys) != n:
        return None
    rx = _rank(xs)
    ry = _rank(ys)
    mx = fmean(rx)
    my = fmean(ry)
    dx = [a - mx for a in rx]
    dy = [b - my for b in ry]
    denom = math.sqrt(sum(a * a for a in dx) * sum(b * b for b in dy))
    if denom == 0:
        return None
    return round(sum(a * b for a, b in zip(dx, dy)) / denom, 3)


def lorenz_and_gini(values):
    cleaned = sorted(max(0.0, float(v or 0)) for v in values)
    n = len(cleaned)
    total = sum(cleaned)
    if n == 0 or total <= 0:
        return {
            "gini": 0.0,
            "top10_share": 0.0,
            "top20_share": 0.0,
            "points": [[0, 0.0], [100, 100.0]],
        }
    weighted = sum((i + 1) * v for i, v in enumerate(cleaned))
    gini = max(0.0, min(1.0, (2.0 * weighted) / (n * total) - (n + 1) / n))
    top10_k = max(1, math.ceil(n * 0.10))
    top20_k = max(1, math.ceil(n * 0.20))
    top10_share = 100.0 * sum(cleaned[-top10_k:]) / total
    top20_share = 100.0 * sum(cleaned[-top20_k:]) / total

    prefix = [0.0]
    running = 0.0
    for v in cleaned:
        running += v
        prefix.append(running)

    points = []
    for pct in range(0, 101, 10):
        pos = (pct / 100.0) * n
        lo = int(pos)
        hi = min(lo + 1, n)
        frac = pos - lo
        cum = prefix[lo] + frac * (prefix[hi] - prefix[lo])
        points.append([pct, round(100.0 * cum / total, 1)])
    return {
        "gini": round(gini, 3),
        "top10_share": round(top10_share, 1),
        "top20_share": round(top20_share, 1),
        "points": points,
    }


def _parse_iso(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _drift_bucket(delta):
    if delta <= -11:
        return "≤ -11"
    if delta <= -2:
        return "-10..-2"
    if delta == -1:
        return "-1"
    if delta == 0:
        return "0 (Khớp)"
    if delta == 1:
        return "+1"
    if delta <= 10:
        return "+2..+10"
    return "≥ +11"


def _dq_dimensions(books, orphan_chapters, total_chapters):
    n = len(books)
    dimensions = {}
    weighted_sum = 0.0
    for key, (label, rule_keys, weight) in RULE_DIMENSIONS.items():
        if n == 0:
            pass_rate = 100.0
            failed = 0
        else:
            rule_set = set(rule_keys)
            failed = sum(1 for b in books if rule_set.intersection(b["issues"]))
            pass_rate = 100.0 * (n - failed) / n
            if SCORE_CHAPTER_CONTENT and key == "integrity" and total_chapters > 0:
                content_rate = 100.0 * (total_chapters - orphan_chapters) / total_chapters
                pass_rate = 0.7 * pass_rate + 0.3 * content_rate
        pass_rate = round(pass_rate, 1)
        dimensions[key] = {
            "label": label,
            "score": pass_rate,
            "failed": failed,
            "rules": list(rule_keys),
        }
        weighted_sum += pass_rate * weight
    score = round(weighted_sum, 1) if n else 100.0
    grade = "A" if score >= 90 else "B" if score >= 75 else "C" if score >= 60 else "D"
    return {
        "score": score,
        "grade": grade,
        "dimensions": dimensions,
    }


def _cooccurrence(books):
    keys = list(QUALITY_RULES)
    index = {k: i for i, k in enumerate(keys)}
    size = len(keys)
    matrix = [[0] * size for _ in range(size)]
    for book in books:
        issues = [issue for issue in book["issues"] if issue in index]
        for a in issues:
            ia = index[a]
            for b in issues:
                matrix[ia][index[b]] += 1
    max_off_diag = 0
    for i in range(size):
        for j in range(size):
            if i != j and matrix[i][j] > max_off_diag:
                max_off_diag = matrix[i][j]
    return {
        "keys": keys,
        "labels": [QUALITY_RULES[k] for k in keys],
        "matrix": matrix,
        "max_off_diag": max_off_diag,
    }


def _drift_analysis(books):
    buckets = dict.fromkeys(DRIFT_BUCKETS, 0)
    abs_drifts = []
    nonzero_abs = []
    exact = 0
    over = 0
    under = 0
    word_mismatches = 0
    total_abs_word_drift = 0
    for book in books:
        delta = int(book.get("recorded", 0)) - int(book.get("actual", 0))
        buckets[_drift_bucket(delta)] += 1
        abs_drifts.append(abs(delta))
        if delta == 0:
            exact += 1
        elif delta > 0:
            over += 1
            nonzero_abs.append(abs(delta))
        else:
            under += 1
            nonzero_abs.append(abs(delta))
        if "recorded_words" in book and "actual_words" in book:
            wdelta = abs(int(book.get("recorded_words") or 0) - int(book.get("actual_words") or 0))
            if wdelta > 0:
                word_mismatches += 1
                total_abs_word_drift += wdelta
    return {
        "exact": exact,
        "over_recorded": over,
        "under_recorded": under,
        "mae": round(fmean(abs_drifts), 2) if abs_drifts else 0.0,
        "drift_mae": round(fmean(nonzero_abs), 2) if nonzero_abs else 0.0,
        "max_abs_drift": max(abs_drifts, default=0),
        "total_abs_drift": sum(abs_drifts),
        "buckets": buckets,
        "word_mismatches": word_mismatches,
        "total_abs_word_drift": total_abs_word_drift,
    }


def _freshness_analysis(books, now):
    buckets = dict.fromkeys(FRESHNESS_BUCKETS, 0)
    ongoing_total = 0
    ongoing_fresh_30d = 0
    ongoing_stale_30d = 0
    ongoing_stale_90d = 0
    ages = []
    for book in books:
        dt = _parse_iso(book.get("new_chap_at")) or _parse_iso(book.get("updated_at"))
        is_ongoing = str(book.get("status", "")).strip().lower() in ONGOING_STATUSES
        if is_ongoing:
            ongoing_total += 1
        if dt is None:
            buckets["Không rõ"] += 1
            continue
        age_days = max(0.0, (now - dt).total_seconds() / 86400.0)
        ages.append(age_days)
        if age_days <= 7:
            buckets["≤ 7 ngày"] += 1
        elif age_days <= 30:
            buckets["8–30 ngày"] += 1
        elif age_days <= 90:
            buckets["31–90 ngày"] += 1
        else:
            buckets["> 90 ngày"] += 1
        if is_ongoing:
            if age_days <= 30:
                ongoing_fresh_30d += 1
            else:
                ongoing_stale_30d += 1
                if age_days > 90:
                    ongoing_stale_90d += 1
    sla_pct = (
        round(100.0 * ongoing_fresh_30d / ongoing_total, 1)
        if ongoing_total else None
    )
    return {
        "buckets": buckets,
        "median_age_days": round(median(ages), 1) if ages else None,
        "ongoing_total": ongoing_total,
        "ongoing_fresh_30d": ongoing_fresh_30d,
        "ongoing_stale_30d": ongoing_stale_30d,
        "ongoing_stale_90d": ongoing_stale_90d,
        "sla_compliance_pct": sla_pct,
    }


def _cohort_trend(books):
    monthly = defaultdict(lambda: {"total": 0, "flagged": 0, "chapters": 0})
    for book in books:
        dt = _parse_iso(book.get("published_at")) or _parse_iso(book.get("created_at"))
        if dt is None:
            continue
        key = dt.strftime("%Y-%m")
        slot = monthly[key]
        slot["total"] += 1
        slot["flagged"] += int(bool(book["issues"]))
        slot["chapters"] += int(book["actual"])
    result = []
    for month in sorted(monthly)[-12:]:
        slot = monthly[month]
        rate = round(100.0 * slot["flagged"] / slot["total"], 1) if slot["total"] else 0.0
        result.append({
            "month": month,
            "total": slot["total"],
            "flagged": slot["flagged"],
            "dq_rate": rate,
            "chapters": slot["chapters"],
        })
    return result


def _genre_breakdown(books):
    groups = defaultdict(list)
    for book in books:
        genres = book.get("genres") or []
        if not genres:
            groups["Chưa gắn thể loại"].append(book)
        else:
            for genre in genres:
                groups[genre].append(book)
    rows = []
    for name, items in groups.items():
        flagged = sum(1 for b in items if b["issues"])
        views = sum(int(b.get("view_count") or 0) for b in items)
        ratings = [float(b["average_rating"]) for b in items if float(b.get("average_rating") or 0) > 0]
        rows.append({
            "genre": name,
            "books": len(items),
            "flagged": flagged,
            "dq_rate": round(100.0 * flagged / len(items), 1),
            "median_chapters": median(b["actual"] for b in items),
            "total_views": views,
            "avg_rating": round(fmean(ratings), 2) if ratings else None,
        })
    rows.sort(key=lambda item: (-item["books"], item["genre"]))
    return rows[:12]


def _engagement_scatter(books, limit=120):
    xs = []
    ys = []
    wpc_xs = []
    wpc_ys = []
    points = []
    for book in books:
        chapters = int(book.get("actual") or 0)
        views = int(book.get("view_count") or 0)
        words = int(book.get("actual_words") or 0)
        wpc = round(words / chapters) if chapters > 0 and words > 0 else 0
        xs.append(chapters)
        ys.append(views)
        if wpc > 0:
            wpc_xs.append(wpc)
            wpc_ys.append(views)
        points.append({
            "id": book["id"],
            "name": book["name"],
            "status": book["status"],
            "chapters": chapters,
            "views": views,
            "bookmarks": int(book.get("bookmark_count") or 0),
            "words_per_chapter": wpc,
            "flagged": bool(book["issues"]),
        })
    if len(points) > limit:
        step = len(points) / limit
        sampled = [points[int(i * step)] for i in range(limit)]
    else:
        sampled = points
    return {
        "spearman_chapters_views": spearman_corr(xs, ys),
        "spearman_wpc_views": spearman_corr(wpc_xs, wpc_ys),
        "points": sampled,
    }


def analyze(books, *, now=None):
    ref_now = _parse_iso(now) if now else datetime.now(timezone.utc)
    chapters = []
    views = []
    groups = defaultdict(list)
    counts = Counter()
    histogram = dict.fromkeys(("0", "1–10", "11–25", "26–50", "51–100", "101+"), 0)
    bins = list(histogram)
    flagged = 0
    total_chapters = 0
    total_words = 0
    total_views = 0
    total_bookmarks = 0
    orphan_content_chapters = 0

    for book in books:
        value = int(book["actual"])
        chapters.append(value)
        view_val = int(book.get("view_count") or 0)
        views.append(view_val)
        groups[book["status"]].append(value)
        histogram[bins[bisect_left((0, 10, 25, 50, 100), value)]] += 1
        counts.update(book["issues"])
        flagged += int(bool(book["issues"]))
        total_chapters += value
        total_words += int(book.get("actual_words") or 0)
        total_views += view_val
        total_bookmarks += int(book.get("bookmark_count") or 0)
        orphan_content_chapters += int(book.get("missing_content_chapters") or 0)

    content_completeness = (
        round(100.0 * (total_chapters - orphan_content_chapters) / total_chapters, 1)
        if total_chapters > 0 else 100.0
    )
    drift = _drift_analysis(books)
    word_reconciled_pct = (
        round(100.0 * (len(books) - drift["word_mismatches"]) / len(books), 1)
        if books else 100.0
    )

    return {
        "chapters": describe(chapters),
        "views": describe(views),
        "by_status": {name: describe(values) for name, values in sorted(groups.items())},
        "flagged": flagged,
        "rules": {key: counts[key] for key in QUALITY_RULES},
        "histogram": histogram,
        "dq": _dq_dimensions(books, orphan_content_chapters, total_chapters),
        "drift": drift,
        "cooccurrence": _cooccurrence(books),
        "concentration": {
            "views": lorenz_and_gini(views),
            "chapters": lorenz_and_gini(chapters),
        },
        "freshness": _freshness_analysis(books, ref_now),
        "cohorts": _cohort_trend(books),
        "by_genre": _genre_breakdown(books),
        "scatter": _engagement_scatter(books),
        "storage_integrity": {
            "total_chapters": total_chapters,
            "orphan_content_chapters": orphan_content_chapters,
            "content_completeness_pct": content_completeness,
            "content_scored": SCORE_CHAPTER_CONTENT,
            "word_reconciled_pct": word_reconciled_pct,
        },
        "totals": {
            "books": len(books),
            "chapters": total_chapters,
            "words": total_words,
            "views": total_views,
            "bookmarks": total_bookmarks,
            "avg_words_per_chapter": round(total_words / total_chapters) if total_chapters > 0 else 0,
        },
    }
