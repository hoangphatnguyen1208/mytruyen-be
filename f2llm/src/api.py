import asyncio
from fastapi import APIRouter, Query, Request, Response
from time import perf_counter

router = APIRouter()

@router.get("/ready")
async def ready(request: Request):
    return {"model": "F2LLM-v2-80M", "backend": "memory", "books": len(request.app.state.index)}

@router.get("/rank")
async def rank(request: Request, response: Response, query: str = Query(max_length=8192), limit: int = Query(10,ge=1,le=100), page: int = Query(1,ge=1,le=1000000)):
    query = query.strip()
    if not query:
        return {"ids": [], "total": 0}
    state = request.app.state
    offset = (page - 1) * limit
    start = perf_counter()
    leading = state.index.leading(query)
    matched = perf_counter()
    vector = None
    if offset + limit > len(leading):
        async with state.lock:
            vector = await asyncio.to_thread(state.encode_query, query)
    encoded = perf_counter()
    result = state.index.page(leading, vector, offset, limit)
    response.headers["Server-Timing"] = (
        f"title;dur={(matched-start)*1000:.1f}, encode;dur={(encoded-matched)*1000:.1f}, "
        f"meaning;dur={(perf_counter()-encoded)*1000:.1f}"
    )
    return result
