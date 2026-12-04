from pathlib import Path
from asyncio import Lock
from time import monotonic

from fastapi import APIRouter, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from app.api.deps import CurrentAdmin, SessionDep
from app.dashboard.report import catalog_query, build_report, demo_report
from app.dashboard.html_report import render_snapshot

router = APIRouter(prefix="/dashboard", tags=["dashboard"])
PAGE = Path(__file__).with_name("index.html")
PUBLIC_TTL = 900
public_lock = Lock()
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


async def get_public_snapshot(session: SessionDep):
    global public_snapshot, public_expires
    async with public_lock:
        if public_snapshot is None or monotonic() >= public_expires:
            rows = (await session.execute(catalog_query(public_only=True))).mappings()
            report = build_report(rows, "published")
            headers = {"Cache-Control": "public, max-age=60"}
            public_snapshot = (
                JSONResponse(report, headers=headers),
                HTMLResponse(render_snapshot(report), headers=headers),
            )
            public_expires = monotonic() + PUBLIC_TTL
        return public_snapshot


@router.get("/public")
async def published_catalog(session: SessionDep):
    data, _ = await get_public_snapshot(session)
    return data


@router.get("/report", response_class=HTMLResponse)
async def public_eda_report(session: SessionDep):
    _, html = await get_public_snapshot(session)
    return html
