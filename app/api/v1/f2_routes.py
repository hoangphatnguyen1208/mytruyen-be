from fastapi import APIRouter, HTTPException, Query, Response, Request
from time import perf_counter
import httpx
from app.api.deps import SessionDep
from app.crud.book import get_book_by_ids
from app.schema.book import BookPublic
from app.schema.response import Pagination, ResponsePage

router = APIRouter()

@router.get("/title", response_model=ResponsePage[BookPublic])
async def title_search(session: SessionDep, request: Request, response: Response,
                       query: str = Query(max_length=300),
                       limit: int = Query(10, ge=1, le=100),
                       page: int = Query(1, ge=1, le=1000000)):
    """Books by title. Accents, case and small typos don't matter."""
    return await ranked_page(session, request, response, "title", query, limit, page)


@router.get("/embedding", response_model=ResponsePage[BookPublic])
@router.get("/meili", response_model=ResponsePage[BookPublic], deprecated=True)
async def embedding_search(session: SessionDep, request: Request, response: Response,
                           query: str = Query(max_length=8192),
                           limit: int = Query(10, ge=1, le=100),
                           page: int = Query(1, ge=1, le=1000000)):
    """Books whose author and synopsis are closest in meaning to the query."""
    response.headers["X-Search-Model"] = "F2LLM-v2-80M-INT8"
    response.headers["X-Search-Backend"] = "pgvector"
    return await ranked_page(session, request, response, "meaning", query, limit, page)


async def ranked_page(session, request, response, mode, query, limit, page):
    start = perf_counter()
    try:
        result = await request.app.state.rank_client.get("/rank",
                                  params={"query": query, "limit": limit, "page": page, "mode": mode})
        result.raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Dịch vụ tìm kiếm tạm thời chưa sẵn sàng") from exc
    ranked = perf_counter()
    ranking = result.json()
    ids = ranking["ids"]
    rows = await get_book_by_ids(session, ids) if ids else []
    by_id = {book.id: book for book in rows if book.published}
    total = ranking["total"]
    timers = [f"rank-http;dur={(ranked-start)*1000:.1f}", f"hydrate;dur={(perf_counter()-ranked)*1000:.1f}"]
    if result.headers.get("server-timing"):
        timers.append(result.headers["server-timing"])
    response.headers["Server-Timing"] = ", ".join(timers)
    return ResponsePage(status_code=200, success=True, message="Search completed successfully",
                        data=[BookPublic.model_validate(by_id[i]) for i in ids if i in by_id],
                        pagination=Pagination(page=page, size=limit, total_items=total,
                                              total_pages=(total + limit - 1) // limit))
