import asyncio
from typing import Literal

from fastapi import APIRouter, Query, Request, Response
from time import perf_counter

router = APIRouter()

@router.get("/ready")
async def ready(request: Request):
    return {"model": "F2LLM-v2-80M", "backend": "memory", "books": len(request.app.state.index)}

@router.get("/rank")
async def rank(request: Request, response: Response, query: str = Query(max_length=8192), limit: int = Query(10,ge=1,le=100), page: int = Query(1,ge=1,le=1000000),
               mode: Literal["title", "meaning"] = "meaning"):
    query = query.strip()
    if not query:
        return {"ids": [], "total": 0}
    state = request.app.state
    offset = (page - 1) * limit
    start = perf_counter()
    if mode == "title":
        ids = state.index.by_title(query)
        response.headers["Server-Timing"] = f"title;dur={(perf_counter()-start)*1000:.1f}"
        return {"ids": ids[offset:offset + limit], "total": len(ids)}
    async with state.lock:
        vector = await asyncio.to_thread(state.encode_query, query)
    encoded = perf_counter()
    ids, total = state.index.by_meaning(vector, offset, limit)
    response.headers["Server-Timing"] = (
        f"encode;dur={(encoded-start)*1000:.1f}, meaning;dur={(perf_counter()-encoded)*1000:.1f}"
    )
    return {"ids": ids, "total": total}
