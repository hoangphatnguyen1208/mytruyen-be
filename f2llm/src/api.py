import asyncio
from fastapi import APIRouter, Query, Request

from .repository import ranked_books

router = APIRouter()

@router.get("/ready")
async def ready(request: Request):
    await request.app.state.pool.fetchval("SELECT 1 FROM mytruyen_search.book_embedding LIMIT 1")
    return {"model":"F2LLM-v2-80M","backend":"pgvector"}

@router.get("/rank")
async def rank(request: Request, query: str = Query(max_length=8192), limit: int = Query(10,ge=1,le=100), page: int = Query(1,ge=1,le=1000000)):
    if not query.strip():
        return {"ids": [], "total": 0}
    async with request.app.state.lock:
        query_vector = await asyncio.to_thread(request.app.state.encode_query, query.strip())
    return await ranked_books(request.app.state.pool, query_vector, page, limit)
