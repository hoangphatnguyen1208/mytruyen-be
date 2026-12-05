"""Serve pages and overview metrics from the same catalog-wide EDA snapshot."""
from collections import defaultdict
from dataclasses import dataclass

from app.dashboard.eda import analyze
from app.dashboard.html_report import render_snapshot
from app.dashboard.report import build_report
from fastapi.responses import HTMLResponse, JSONResponse

PAGE_SIZE = 15


@dataclass
class Snapshot:
    generated_at: str
    summaries: dict
    flagged: dict
    data: JSONResponse
    html: HTMLResponse

    def view(self, status, issue, page):
        matches = self.flagged.get((status, issue), ())
        total = len(matches)
        page = min(page, max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE))
        start = (page - 1) * PAGE_SIZE
        return dict(generated_at=self.generated_at, statuses=sorted(self.summaries.keys() - {""}),
                    summary=self.summaries[status], total_matches=total, page=page,
                    books=matches[start:start + PAGE_SIZE])


def build_snapshot(rows):
    report = build_report(rows, "published")
    books = report["books"]
    groups = defaultdict(list)
    flagged = defaultdict(list)
    for book in books:
        status = book["status"]
        groups[status].append(book)
        if book["issues"]:
            for scope in ("", status):
                for issue in ("", *book["issues"]):
                    flagged[scope, issue].append(book)

    summaries = {}
    for scope, group in {**groups, "": books}.items():
        profile = analyze(group)
        summaries[scope] = dict(total=len(group), median=profile["chapters"]["median"],
                                flagged=profile["flagged"], rules=profile["rules"],
                                histogram=profile["histogram"])
    headers = {"Cache-Control": "public, max-age=60"}
    return Snapshot(report["generated_at"], summaries, flagged,
                    JSONResponse(report, headers=headers),
                    HTMLResponse(render_snapshot(report), headers=headers))
