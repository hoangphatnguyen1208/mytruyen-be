import httpx
import pytest

from app.core.config import settings
from app.main import app
from app.models import Book, BookStatus

ROOT = settings.API_V1_STR + "/search/"


@pytest.fixture
async def ranker(db_session, test_admin, monkeypatch):
    """A stand-in for catalog-search that records what it was asked."""
    db_session.add(BookStatus(id=1, name="Hoàn thành", slug="hoan-thanh"))
    for book_id in (1, 2, 3):
        db_session.add(Book(id=book_id, name=f"Truyện {book_id}", slug=f"truyen-{book_id}", kind=1, sex=1,
                            status_id=1, synopsis="", note="", creator_id=test_admin.id, poster={},
                            published=book_id != 2))
    await db_session.commit()
    asked = []

    def rank(request):
        asked.append(dict(request.url.params))
        return httpx.Response(200, json={"ids": [3, 2, 1], "total": 7})

    async with httpx.AsyncClient(base_url="http://rank", transport=httpx.MockTransport(rank)) as fake:
        monkeypatch.setattr(app.state, "rank_client", fake, raising=False)
        yield asked


@pytest.mark.parametrize("route, mode", [("title", "title"), ("embedding", "meaning"), ("meili", "meaning")])
async def test_each_route_uses_its_own_mode(client, ranker, route, mode):
    response = await client.get(ROOT + route, params={"query": "kiếm", "limit": 3, "page": 2})
    assert response.status_code == 200
    assert ranker == [{"query": "kiếm", "limit": "3", "page": "2", "mode": mode}]
    body = response.json()
    # Ranker order is kept, and a book hidden a moment ago is left out.
    assert [book["id"] for book in body["data"]] == [3, 1]
    assert body["pagination"] == {"page": 2, "size": 3, "total_items": 7, "total_pages": 3}
    assert ("X-Search-Model" in response.headers) == (mode == "meaning")


async def test_unavailable_ranker_is_reported(client, monkeypatch):
    down = httpx.MockTransport(lambda request: httpx.Response(500))
    async with httpx.AsyncClient(base_url="http://rank", transport=down) as fake:
        monkeypatch.setattr(app.state, "rank_client", fake, raising=False)
        assert (await client.get(ROOT + "title", params={"query": "a"})).status_code == 503
