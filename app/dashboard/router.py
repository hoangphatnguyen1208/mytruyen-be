from pathlib import Path
import asyncio
from contextlib import asynccontextmanager
import logging
from typing import Literal
from time import monotonic

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from app.api.deps import CurrentAdmin, SessionDep
from app.dashboard.report import catalog_query, build_report, demo_report
from app.core.db import async_session_factory
from app.dashboard.snapshot import build_snapshot

router = APIRouter(prefix="/dashboard", tags=["dashboard"])
PAGE = Path(__file__).with_name("index.html")
PUBLIC_TTL = 900
public_lock = asyncio.Lock()
refresh_task = None
logger = logging.getLogger(__name__)
public_snapshot = None
public_expires = 0.0


@router.get("/", include_in_schema=False)
async def dashboard():
    return FileResponse(PAGE)


@router.get("/demo")
async def sample_snapshot():
    return demo_report()


@router.get("/snapshot")
async def catalog_snapshot(admin: CurrentAdmin, session: SessionDep, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    rows = (await session.execute(catalog_query())).mappings()
    return build_report(rows, "catalog")



async def rebuild(session):
    global public_snapshot, public_expires
    async with public_lock:
        if public_snapshot is None or monotonic() >= public_expires:
            rows = (await session.execute(catalog_query(public_only=True))).mappings().all()
            public_snapshot = await asyncio.to_thread(build_snapshot, rows)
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
async def catalog_view(session: SessionDep, status: str = "", page: int = Query(1, ge=1),
                       issue: Literal["", "author", "synopsis", "outlier", "count"] = ""):
    snapshot = await get_public_snapshot(session)
    if status not in snapshot.summaries:
        raise HTTPException(404, "Unknown catalog status")
    return JSONResponse(snapshot.view(status, issue, page))


@router.get("/public")
async def published_catalog(session: SessionDep):
    return (await get_public_snapshot(session)).data


@router.get("/report", response_class=HTMLResponse)
async def public_eda_report(session: SessionDep):
    return (await get_public_snapshot(session)).html
