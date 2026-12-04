from pathlib import Path
from asyncio import Lock
from time import monotonic

from fastapi import APIRouter, Response
from fastapi.responses import FileResponse, JSONResponse

from app.api.deps import CurrentAdmin, SessionDep
from app.dashboard.report import catalog_query, build_report, demo_report

router = APIRouter(prefix="/dashboard", tags=["dashboard"])
PAGE = Path(__file__).with_name("index.html")
PUBLIC_TTL = 900
public_lock = Lock()
public_response = None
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


@router.get("/public")
async def published_catalog(session: SessionDep):
    global public_response, public_expires
    async with public_lock:
        if public_response is None or monotonic() >= public_expires:
            rows = (await session.execute(catalog_query(public_only=True))).mappings()
            public_response = JSONResponse(
                build_report(rows, "published"),
                headers={"Cache-Control": "public, max-age=60"},
            )
            public_expires = monotonic() + PUBLIC_TTL
        return public_response
