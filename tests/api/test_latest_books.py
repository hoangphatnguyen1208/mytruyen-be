import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from app.core.config import settings
from app.models import Author, Book, BookGenre, Genre
from app.service import book as service

PATH = settings.API_V1_STR + "/books/latest"


@pytest.fixture(autouse=True)
def empty_cache(monkeypatch):
    monkeypatch.setattr(service, "latest_loaded_at", None)
    monkeypatch.setattr(service, "latest_books", [])


@pytest.fixture
async def books(db_session, test_admin):
    author = Author(name="Loạn")
    db_session.add_all([author, Genre(id=1, name="Tiên Hiệp", slug="tien-hiep"), Genre(id=2, name="Đô Thị", slug="do-thi")])
    await db_session.commit()
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    for i in range(1, 15):
        db_session.add(Book(id=i, name=f"B{i}", slug=f"b{i}", kind=1, sex=1, status_id=1, synopsis="long", note="",
                            chapter_count=i, author_id=author.id if i != 13 else None, creator_id=test_admin.id,
                            poster={}, published=i != 14, new_chap_at=start + timedelta(hours=min(i, 12))))
    db_session.add_all([BookGenre(book_id=12, genre_id=1), BookGenre(book_id=12, genre_id=2)])
    await db_session.commit()
    return db_session


async def test_lists_ten_newest_published_books_once_each(client, books):
    response = await client.get(PATH)
    assert response.status_code == 200 and response.headers["Cache-Control"] == "public, max-age=30"
    data = response.json()["data"]
    assert [book["id"] for book in data] == [13, 12, 11, 10, 9, 8, 7, 6, 5, 4]
    assert data[0]["author"] is None and data[0]["genre"] is None
    assert data[1]["author"] == "Loạn" and data[1]["genre"] in ("Tiên Hiệp", "Đô Thị")
    assert set(data[0]) == {"id", "name", "slug", "author", "genre", "chapter_count", "new_chap_at"}


async def test_database_is_asked_once_until_the_cache_expires(monkeypatch):
    calls, now = [], [100.0]

    async def load(session, limit):
        calls.append(limit)
        await asyncio.sleep(0)
        return [len(calls)]

    monkeypatch.setattr(service.crud_book, "get_latest_books", load)
    monkeypatch.setattr(service, "monotonic", lambda: now[0])
    monkeypatch.setattr(service, "latest_lock", asyncio.Lock())
    assert await asyncio.gather(*(service.get_latest_books(None) for _ in range(50))) == [[1]] * 50
    now[0] += 29
    assert await service.get_latest_books(None) == [1]
    now[0] += 1
    assert await service.get_latest_books(None) == [2]
    assert calls == [10, 10]


async def test_failed_load_is_tried_again(monkeypatch):
    async def fail(session, limit):
        raise RuntimeError

    async def load(session, limit):
        return ["ok"]

    monkeypatch.setattr(service, "latest_lock", asyncio.Lock())
    monkeypatch.setattr(service.crud_book, "get_latest_books", fail)
    with pytest.raises(RuntimeError):
        await service.get_latest_books(None)
    monkeypatch.setattr(service.crud_book, "get_latest_books", load)
    assert await service.get_latest_books(None) == ["ok"]
