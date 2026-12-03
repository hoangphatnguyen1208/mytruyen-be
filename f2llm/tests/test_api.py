import asyncio
from unittest.mock import AsyncMock, Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api import router
from src.main import app


def test_public_backend_can_use_rank_and_readiness_routes():
    assert {"/rank", "/ready"} <= {route.path for route in app.routes}


def test_empty_search_and_invalid_page():
    test_app = FastAPI()
    test_app.include_router(router)
    with TestClient(test_app) as client:
        assert client.get("/rank", params={"query": "  "}).json() == {"ids": [], "total": 0}
        assert client.get("/rank", params={"query": "truyện", "page": 0}).status_code == 422


def test_rank_preserves_order_and_passes_pagination_to_repository(monkeypatch):
    test_app = FastAPI()
    test_app.include_router(router)
    test_app.state.pool = object()
    test_app.state.lock = asyncio.Lock()
    test_app.state.encode_query = Mock(return_value="[0.1,0.2]")
    ranked = AsyncMock(return_value={"ids": [12, 3], "total": 7})
    monkeypatch.setattr("src.api.ranked_books", ranked)

    with TestClient(test_app) as client:
        response = client.get("/rank", params={"query": "  kiếm hiệp  ", "page": 2, "limit": 2})

    assert response.status_code == 200
    assert response.json() == {"ids": [12, 3], "total": 7}
    test_app.state.encode_query.assert_called_once_with("kiếm hiệp")
    ranked.assert_awaited_once_with(test_app.state.pool, "[0.1,0.2]", 2, 2)
