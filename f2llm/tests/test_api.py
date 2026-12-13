import asyncio
import struct
from unittest.mock import AsyncMock, Mock

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api import router
from src.index import DIMENSIONS, SearchIndex
from src.main import app
from src.repository import refresh_book


@pytest.fixture
def service():
    service = FastAPI()
    service.include_router(router)
    service.state.lock = asyncio.Lock()
    service.state.index = SearchIndex()
    for i, name in enumerate(["Kiếm Lai", "Kiếm Đến", "Già Thiên"], 1):
        service.state.index.put(i, name, name, np.eye(1, DIMENSIONS, i, np.float32)[0])
    service.state.encode_query = Mock(return_value=np.eye(1, DIMENSIONS, 3, np.float32)[0])
    return service


def test_public_backend_can_use_rank_and_readiness_routes():
    assert {"/rank", "/ready"} <= {route.path for route in app.routes}


def test_empty_search_and_invalid_page(service):
    with TestClient(service) as client:
        assert client.get("/rank", params={"query": "  "}).json() == {"ids": [], "total": 0}
        assert client.get("/rank", params={"query": "truyện", "page": 0}).status_code == 422
        assert client.get("/ready").json()["books"] == 3


def test_title_search_never_runs_the_model(service):
    with TestClient(service) as client:
        def rank(**params):
            return client.get("/rank", params={"mode": "title", **params}).json()

        assert rank(query="kiem", limit=1) == {"ids": [1], "total": 2}
        assert rank(query="kiem", limit=1, page=2) == {"ids": [2], "total": 2}
        assert rank(query="giaf thien") == {"ids": [3], "total": 1}
        assert rank(query="không có") == {"ids": [], "total": 0}
    service.state.encode_query.assert_not_called()


def test_search_by_meaning_is_the_default_and_ignores_titles(service):
    with TestClient(service) as client:
        response = client.get("/rank", params={"query": "  kiem lai ", "limit": 2})
        assert response.json() == {"ids": [3, 1], "total": 3}
        assert client.get("/rank", params={"query": "x", "mode": "other"}).status_code == 422
    service.state.encode_query.assert_called_once_with("kiem lai")


async def refresh(index, row):
    await refresh_book(Mock(fetchrow=AsyncMock(return_value=row)), index, 7)


def test_events_update_the_index():
    index = SearchIndex()
    embedding = struct.pack(f">HH{DIMENSIONS}f", DIMENSIONS, 0, 0.5, *[0] * (DIMENSIONS - 1))
    asyncio.run(refresh(index, {"book_id": 7, "name": "Mới", "slug": "moi", "embedding": embedding}))
    assert index.by_title("moi") == [7] and index.vectors[0, 0] == 0.5 and index.embedded[0]
    asyncio.run(refresh(index, {"book_id": 7, "name": "Sửa", "slug": "sua", "embedding": None}))
    assert index.by_title("sua") == [7] and not index.embedded[0]
    asyncio.run(refresh(index, None))
    assert len(index) == 0
