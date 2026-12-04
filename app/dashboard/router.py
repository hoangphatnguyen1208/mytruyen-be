from pathlib import Path

from fastapi import APIRouter, Response
from fastapi.responses import FileResponse

from app.api.deps import CurrentAdmin, SessionDep
from app.dashboard.report import CATALOG_QUERY, build_report, demo_report

router = APIRouter(prefix="/dashboard", tags=["dashboard"])
PAGE = Path(__file__).with_name("index.html")


@router.get("/", include_in_schema=False)
async def dashboard():
    return FileResponse(PAGE)


@router.get("/demo")
async def sample_snapshot():
    return demo_report()


@router.get("/snapshot")
async def catalog_snapshot(admin: CurrentAdmin, session: SessionDep, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    rows = (await session.execute(CATALOG_QUERY)).mappings()
    return build_report(rows, "catalog")
