from pathlib import Path
import asyncio
from contextlib import asynccontextmanager
import logging
from typing import Literal
from time import monotonic

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from app.api.deps import CurrentAdmin, SessionDep
from app.core.db import async_session_factory
from app.dashboard.report import build_report, demo_report, fetch_catalog_data
from app.dashboard.snapshot import build_snapshot, build_snapshot_from_report

router = APIRouter(prefix="/dashboard", tags=["dashboard"])
PAGE = Path(__file__).with_name("index.html")
PUBLIC_TTL = 900
public_lock = asyncio.Lock()
refresh_task = None
logger = logging.getLogger(__name__)
public_snapshot = None
public_expires = 0.0
demo_snapshot_cache = None

IssueFilter = Literal[
    "",
    "author",
    "synopsis",
    "genre",
    "count",
    "word_drift",
    "index_gap",
    "zero_chapters",
    "outlier",
]


@router.get("/", include_in_schema=False)
async def dashboard():
    return FileResponse(PAGE)


@router.get("/demo")
async def sample_snapshot():
    return demo_report()


def get_demo_snapshot():
    global demo_snapshot_cache
    if demo_snapshot_cache is None:
        demo_snapshot_cache = build_snapshot_from_report(demo_report(), ttl_seconds=PUBLIC_TTL)
    return demo_snapshot_cache


@router.get("/snapshot")
async def catalog_snapshot(admin: CurrentAdmin, session: SessionDep, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    rows, genre_map, pipeline, query_ms = await fetch_catalog_data(session, public_only=False)
    return build_report(rows, "catalog", genre_map=genre_map, pipeline=pipeline, query_ms=query_ms)


async def rebuild(session):
    global public_snapshot, public_expires
    async with public_lock:
        if public_snapshot is None or monotonic() >= public_expires:
            rows, genre_map, pipeline, query_ms = await fetch_catalog_data(session, public_only=True)
            public_snapshot = await asyncio.to_thread(
                build_snapshot,
                rows,
                genre_map=genre_map,
                pipeline=pipeline,
                query_ms=query_ms,
                ttl_seconds=PUBLIC_TTL,
            )
            public_expires = monotonic() + PUBLIC_TTL
    return public_snapshot


async def refresh():
    global public_expires
    try:
        async with async_session_factory() as session:
            await rebuild(session)
    except Exception:
        public_expires = monotonic() + 30
        logger.exception("Dashboard snapshot refresh failed")


def schedule_refresh():
    global refresh_task
    if refresh_task is None or refresh_task.done():
        refresh_task = asyncio.create_task(refresh())
    return refresh_task


async def refresh_loop():
    while True:
        await schedule_refresh()
        await asyncio.sleep(max(1, public_expires - monotonic()))


@asynccontextmanager
async def dashboard_cache():
    timer = asyncio.create_task(refresh_loop())
    try:
        yield
    finally:
        tasks = [task for task in (timer, refresh_task) if task and not task.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def get_public_snapshot(session):
    if public_snapshot is None:
        return await rebuild(session)
    if monotonic() >= public_expires:
        schedule_refresh()
    return public_snapshot


@router.get("/view")
async def catalog_view(
    session: SessionDep,
    status: str = "",
    genre: str = "",
    search: str = "",
    page: int = Query(1, ge=1),
    issue: IssueFilter = "",
    source: Literal["published", "demo"] = "published",
):
    snapshot = get_demo_snapshot() if source == "demo" else await get_public_snapshot(session)
    if status not in snapshot.summaries:
        raise HTTPException(404, "Unknown catalog status")
    return JSONResponse(snapshot.view(status=status, issue=issue, page=page, genre=genre, search=search))


@router.get("/public")
async def published_catalog(session: SessionDep):
    return (await get_public_snapshot(session)).data


@router.get("/report", response_class=HTMLResponse)
async def public_eda_report(
    session: SessionDep,
    source: Literal["published", "demo"] = "published",
):
    snapshot = get_demo_snapshot() if source == "demo" else await get_public_snapshot(session)
    return snapshot.html
