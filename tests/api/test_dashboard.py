from app.api.deps import get_current_admin
from app.core.config import settings
from app.main import app
from app.models import BookGenre


async def test_demo_is_public_and_live_data_is_private(client):
    path = f"{settings.API_V1_STR}/dashboard"
    assert (await client.get(path + "/")).status_code == 200
    demo = (await client.get(path + "/demo")).json()
    assert demo["source"] == "demo"
    assert len(demo["books"]) == 16
    assert sum(bool(book["issues"]) for book in demo["books"]) == 6
    assert demo["books"][7]["issues"] == ["outlier"]
    assert (await client.get(path + "/snapshot")).status_code == 401


async def test_live_chapter_count_and_missing_fields(
    client, db_session, test_admin, test_book, test_chapter, test_genre
):
    test_book.author_id = None
    test_book.synopsis = "  "
    test_book.chapter_count = 3
    db_session.add(test_book)
    db_session.add(BookGenre(book_id=test_book.id, genre_id=test_genre.id))
    await db_session.commit()
    app.dependency_overrides[get_current_admin] = lambda: test_admin
    try:
        response = await client.get(f"{settings.API_V1_STR}/dashboard/snapshot")
    finally:
        app.dependency_overrides.pop(get_current_admin)
    assert response.status_code == 200
    book, = response.json()["books"]
    assert (book["actual"], book["recorded"]) == (1, 3)
    assert book["issues"] == ["author", "synopsis", "count"]
