import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError

from search_harness.contract import SearchRequest, SearchResult

router = APIRouter()


@router.post("/ai", response_model=SearchResult)
async def ai_search(body: SearchRequest, request: Request):
    try:
        response = await request.app.state.harness_client.post("/search", json=body.model_dump(mode="json"))
        response.raise_for_status()
        return SearchResult.model_validate_json(response.content)
    except (httpx.HTTPError, ValidationError) as exc:
        raise HTTPException(503, "AI Search tạm thời chưa sẵn sàng.") from exc
