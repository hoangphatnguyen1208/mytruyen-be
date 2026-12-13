import logging

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import Field, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import SessionDep
from app.crud.story_match import StoryMatch, match_stories
from search_harness.contract import SearchRequest, SearchResult

logger = logging.getLogger("main")
router = APIRouter()


class AISearchResult(SearchResult):
    stories: list[StoryMatch] = Field(default_factory=list)


@router.post("/ai", response_model=AISearchResult)
async def ai_search(body: SearchRequest, request: Request, session: SessionDep):
    try:
        response = await request.app.state.harness_client.post("/search", json=body.model_dump(mode="json"))
        response.raise_for_status()
        result = AISearchResult.model_validate_json(response.content)
    except (httpx.HTTPError, ValidationError) as exc:
        raise HTTPException(503, "AI Search tạm thời chưa sẵn sàng.") from exc
    try:
        result.stories = await match_stories(session, result.titles)
    except SQLAlchemyError:
        # The answer is still useful without links into the catalog.
        logger.exception("Could not match AI search titles to the catalog")
    return result
