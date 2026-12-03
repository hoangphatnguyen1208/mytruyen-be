import asyncio
from fastapi import APIRouter, Query, Request, Response
from time import perf_counter

from .repository import ranked_books

router = APIRouter()

@router.get("/ready")
async def ready(request: Request):
    await request.app.state.pool.fetchval("SELECT 1 FROM mytruyen_search.book_embedding LIMIT 1")
    return {"model":"F2LLM-v2-80M","backend":"pgvector"}

@router.get("/rank")
async def rank(request: Request, response: Response, query: str = Query(max_length=8192), limit: int = Query(10,ge=1,le=100), page: int = Query(1,ge=1,le=1000000)):
    if not query.strip():
        return {"ids": [], "total": 0}
    start = perf_counter()
    async with request.app.state.lock:
        query_vector = await asyncio.to_thread(request.app.state.encode_query, query.strip())
    encoded = perf_counter()
    result = await ranked_books(request.app.state.pool, query_vector, page, limit)
    response.headers["Server-Timing"] = (
        f"encode;dur={(encoded-start)*1000:.1f}, vector-db;dur={(perf_counter()-encoded)*1000:.1f}"
    )
    return result
