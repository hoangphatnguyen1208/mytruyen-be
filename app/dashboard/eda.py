"""Descriptive analysis over the dashboard's one-row-per-book snapshot."""

from bisect import bisect_left
from collections import Counter, defaultdict
from statistics import fmean, median, pstdev, quantiles


QUALITY_RULES = {
    "author": "Thiếu tác giả",
    "synopsis": "Thiếu mô tả",
    "count": "Lệch số chương",
    "outlier": "Ngoại lệ thống kê",
}


def describe(values):
    if not values:
        return dict(n=0, minimum=None, q1=None, median=None, mean=None,
                    q3=None, maximum=None, std=None)
    quartiles = (quantiles(values, n=4, method="inclusive")
                 if len(values) > 1 else [values[0]] * 3)
    return dict(n=len(values), minimum=min(values), q1=quartiles[0],
                median=median(values), mean=fmean(values), q3=quartiles[2],
                maximum=max(values), std=pstdev(values))


def analyze(books):
    chapters = []
    groups = defaultdict(list)
    counts = Counter()
    histogram = dict.fromkeys(("0", "1–10", "11–25", "26–50", "51–100", "101+"), 0)
    bins = list(histogram)
    flagged = 0
    for book in books:
        value = book["actual"]
        chapters.append(value)
        groups[book["status"]].append(value)
        histogram[bins[bisect_left((0, 10, 25, 50, 100), value)]] += 1
        counts.update(book["issues"])
        flagged += bool(book["issues"])
    return {
        "chapters": describe(chapters),
        "by_status": {name: describe(values) for name, values in sorted(groups.items())},
        "flagged": flagged,
        "rules": {key: counts[key] for key in QUALITY_RULES},
        "histogram": histogram,
    }
