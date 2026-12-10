"""Serve paged views, rich EDA profiles, and standalone HTML from one catalog snapshot."""

from collections import defaultdict
from dataclasses import dataclass
from time import perf_counter

from fastapi.responses import HTMLResponse, JSONResponse

from app.dashboard.eda import analyze
from app.dashboard.html_report import render_snapshot
from app.dashboard.report import build_report

PAGE_SIZE = 15


def _compact_summary(profile):
    return {
        "total": profile["totals"]["books"],
        "median": profile["chapters"]["median"],
        "flagged": profile["flagged"],
        "rules": profile["rules"],
        "histogram": profile["histogram"],
        "chapters": profile["chapters"],
        "views": profile["views"],
        "by_status": profile["by_status"],
        "dq": profile["dq"],
        "drift": profile["drift"],
        "cooccurrence": profile["cooccurrence"],
        "concentration": profile["concentration"],
        "freshness": profile["freshness"],
        "cohorts": profile["cohorts"],
        "by_genre": profile["by_genre"],
        "scatter": profile["scatter"],
        "storage_integrity": profile["storage_integrity"],
        "totals": profile["totals"],
    }


@dataclass
class Snapshot:
    source: str
    generated_at: str
    statuses: list[str]
    genres: list[str]
    summaries: dict
    books: list[dict]
    flagged: dict
    pipeline: dict
    telemetry: dict
    data: JSONResponse
    html: HTMLResponse

    def view(self, status="", issue="", page=1, genre="", search=""):
        if not genre and not search:
            summary = self.summaries[status]
            matches = self.flagged.get((status, issue), ())
        else:
            q = search.strip().lower()
            scoped = [
                b for b in self.books
                if (not status or b["status"] == status)
                and (not genre or genre in (b.get("genres") or ()))
            ]
            summary = _compact_summary(analyze(scoped, now=self.generated_at))
            matches = [
                b for b in scoped
                if b["issues"]
                and (not issue or issue in b["issues"])
                and (not q or q in b["name"].lower())
            ]

        total = len(matches)
        page = min(page, max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE))
        start = (page - 1) * PAGE_SIZE
        return {
            "source": self.source,
            "generated_at": self.generated_at,
            "statuses": self.statuses,
            "genres": self.genres,
            "summary": summary,
            "pipeline": self.pipeline,
            "telemetry": self.telemetry,
            "total_matches": total,
            "page": page,
            "page_size": PAGE_SIZE,
            "books": matches[start:start + PAGE_SIZE],
        }


def build_snapshot_from_report(report, *, ttl_seconds=900):
    started = perf_counter()
    books = report["books"]
    groups = defaultdict(list)
    flagged = defaultdict(list)
    genre_set = set()
    for book in books:
        status = book["status"]
        groups[status].append(book)
        for genre in book.get("genres") or ():
            genre_set.add(genre)
        if book["issues"]:
            for scope in ("", status):
                for issue in ("", *book["issues"]):
                    flagged[scope, issue].append(book)

    summaries = {}
    for scope, group in {**groups, "": books}.items():
        profile = analyze(group, now=report["generated_at"])
        summaries[scope] = _compact_summary(profile)

    html_doc = render_snapshot(report, profile=analyze(books, now=report["generated_at"]))
    build_ms = round((perf_counter() - started) * 1000, 2)
    telemetry = {
        "query_ms": (report.get("telemetry") or {}).get("query_ms"),
        "build_ms": build_ms,
        "ttl_seconds": ttl_seconds,
        "books_scanned": len(books),
        "chapters_counted": summaries[""]["totals"]["chapters"],
    }
    report["telemetry"] = telemetry
    headers = {"Cache-Control": "public, max-age=60"}
    return Snapshot(
        source=report["source"],
        generated_at=report["generated_at"],
        statuses=sorted(groups.keys()),
        genres=sorted(genre_set),
        summaries=summaries,
        books=books,
        flagged=flagged,
        pipeline=report.get("pipeline") or {"available": False},
        telemetry=telemetry,
        data=JSONResponse(report, headers=headers),
        html=HTMLResponse(html_doc, headers=headers),
    )


def build_snapshot(rows, *, genre_map=None, pipeline=None, query_ms=None, ttl_seconds=900):
    report = build_report(
        rows,
        "published",
        genre_map=genre_map,
        pipeline=pipeline,
        query_ms=query_ms,
    )
    return build_snapshot_from_report(report, ttl_seconds=ttl_seconds)
