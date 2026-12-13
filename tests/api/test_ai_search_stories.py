import httpx
import pytest
from sqlalchemy.exc import OperationalError

from app.core.config import settings
from app.crud.story_match import match_stories
from app.main import app
from app.models import Author, Book

PATH = settings.API_V1_STR + "/search/ai"


@pytest.fixture
async def catalog(db_session, test_admin):
    author = Author(name="Vong Ngữ", local_name="Vong Ngữ", avatar="")
    db_session.add(author)
    await db_session.commit()
    names = ["Phàm Nhân Tu Tiên", "Phàm Nhân Tu Tiên: Ngoại Truyện", "Phàm Nhân Tu Tiên Giả",
             "Sau Phàm Nhân Tu Tiên", "Già Thiên", "Già Thiên Hậu Truyện", "Kiếm", "Kiếm Lai"]
    for index, name in enumerate(names + ["Truyện Ẩn"]):
        db_session.add(Book(
            name=name, slug=f"book-{index}", kind=1, sex=1, status_id=1, synopsis="", note="",
            author_id=author.id, creator_id=test_admin.id, poster={"300": "p.jpg"},
            chapter_count=index, published=name != "Truyện Ẩn"))
    await db_session.commit()
    return db_session


async def found(session, *titles):
    return [(story.name, story.exact) for story in await match_stories(session, list(titles))]


async def test_same_title_comes_before_titles_that_extend_it(catalog):
    assert await found(catalog, "Phàm nhân tu tiên") == [
        ("Phàm Nhân Tu Tiên", True), ("Phàm Nhân Tu Tiên Giả", False),
        ("Phàm Nhân Tu Tiên: Ngoại Truyện", False)]


async def test_exact_match_of_a_second_title_is_listed_first(catalog):
    assert await found(catalog, "Già Thiên Hậu", "“Kiếm Lai”") == [
        ("Kiếm Lai", True), ("Già Thiên Hậu Truyện", False)]


async def test_short_unpublished_and_unknown_titles_do_not_match_loosely(catalog):
    assert await found(catalog, "Kiếm") == [("Kiếm", True)]
    assert await found(catalog, "Truyện Ẩn", "Không Có", "%", " ") == []


async def call(client, monkeypatch, payload):
    harness = httpx.AsyncClient(
        base_url="http://harness",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload)))
    monkeypatch.setattr(app.state, "harness_client", harness, raising=False)
    async with harness:
        return await client.post(PATH, json={"query": "Hàn Lập là ai?", "mode": "research"})


async def test_endpoint_adds_catalog_stories(client, catalog, monkeypatch):
    response = await call(client, monkeypatch, {"status": "answered", "titles": ["Già Thiên"]})
    assert response.status_code == 200
    assert response.json()["stories"][0] == {
        "name": "Già Thiên", "slug": "book-4", "author": "Vong Ngữ", "poster": {"300": "p.jpg"},
        "chapter_count": 4, "exact": True}


async def test_endpoint_accepts_a_harness_without_titles(client, catalog, monkeypatch):
    response = await call(client, monkeypatch, {"status": "insufficient"})
    assert response.status_code == 200 and response.json()["stories"] == []


async def test_catalog_failure_keeps_the_answer(client, monkeypatch):
    async def fail(*_):
        raise OperationalError("select", {}, Exception("down"))

    monkeypatch.setattr("app.api.v1.ai_search.match_stories", fail)
    response = await call(client, monkeypatch, {"status": "answered", "titles": ["Già Thiên"]})
    assert response.status_code == 200 and response.json()["status"] == "answered"
