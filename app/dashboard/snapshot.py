"""Serve paged views, rich EDA profiles, and standalone HTML from one catalog snapshot."""

from collections import defaultdict
from dataclasses import dataclass
import json
from time import perf_counter
import zlib

from fastapi.responses import HTMLResponse, JSONResponse, Response

from app.dashboard.eda import analyze
from app.dashboard.html_report import render_snapshot
from app.dashboard.report import build_report

PAGE_SIZE = 15
CACHE_HEADERS = {"Cache-Control": "public, max-age=60"}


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
    data: Response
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


def _assemble(report, summaries, html, data):
    books = report["books"]
    flagged = defaultdict(list)
    statuses, genres = set(), set()
    for book in books:
        statuses.add(book["status"])
        genres.update(book.get("genres") or ())
        if book["issues"]:
            for scope in ("", book["status"]):
                for issue in ("", *book["issues"]):
                    flagged[scope, issue].append(book)
    return Snapshot(
        source=report["source"],
        generated_at=report["generated_at"],
        statuses=sorted(statuses),
        genres=sorted(genres),
        summaries=summaries,
        books=books,
        flagged=flagged,
        pipeline=report.get("pipeline") or {"available": False},
        telemetry=report["telemetry"],
        data=data,
        html=html,
    )


def pack_snapshot(snapshot):
    """Serialize a built snapshot so other workers can serve it without recomputing."""
    computed = JSONResponse({"summaries": snapshot.summaries, "html": snapshot.html.body.decode()})
    # JSON escapes newlines inside strings, so the first raw one separates the two documents.
    return zlib.compress(computed.body + b"\n" + snapshot.data.body, 1)


def unpack_snapshot(packed):
    computed, report = zlib.decompress(packed).split(b"\n", 1)
    computed = json.loads(computed)
    return _assemble(
        json.loads(report),
        computed["summaries"],
        HTMLResponse(computed["html"], headers=CACHE_HEADERS),
        Response(report, media_type="application/json", headers=CACHE_HEADERS),
    )


def build_snapshot_from_report(report, *, ttl_seconds=900):
    started = perf_counter()
    books = report["books"]
    groups = defaultdict(list)
    for book in books:
        groups[book["status"]].append(book)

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
    return _assemble(
        report,
        summaries,
        HTMLResponse(html_doc, headers=CACHE_HEADERS),
        JSONResponse(report, headers=CACHE_HEADERS),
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
