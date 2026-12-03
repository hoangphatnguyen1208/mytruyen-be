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
