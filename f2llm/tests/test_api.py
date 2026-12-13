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


def test_titles_then_meaning_and_the_model_runs_only_when_needed(service):
    with TestClient(service) as client:
        def rank(**params):
            return client.get("/rank", params=params).json()

        assert rank(query="kiem", limit=2) == {"ids": [1, 2], "total": 3}
        service.state.encode_query.assert_not_called()
        assert rank(query="kiem", limit=2, page=2) == {"ids": [3], "total": 3}
        service.state.encode_query.assert_called_once_with("kiem")
        assert rank(query="  che trời  ", limit=2) == {"ids": [3, 1], "total": 3}
        service.state.encode_query.assert_called_with("che trời")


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
