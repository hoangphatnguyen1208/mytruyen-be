from app.api.deps import get_current_admin
from app.core.config import settings
from app.dashboard import router as dashboard_router
from app.dashboard.report import catalog_query
from app.main import app
from app.models import BookGenre, Chapter, ChapterContent, Genre


async def test_demo_is_public_and_live_data_is_private(client):
    path = f"{settings.API_V1_STR}/dashboard"
    page = await client.get(path + "/")
    assert page.status_code == 200
    assert "Data Platform Observability" in page.text

    demo = (await client.get(path + "/demo")).json()
    assert demo["source"] == "demo"
    assert len(demo["books"]) == 40
    assert sum(bool(book["issues"]) for book in demo["books"]) >= 10
    assert demo["pipeline"]["available"] is True
    assert demo["pipeline"]["source_books"] == 40

    demo_view = (await client.get(path + "/view", params={"source": "demo"})).json()
    assert demo_view["source"] == "demo"
    assert demo_view["summary"]["total"] == 40
    assert len(demo_view["genres"]) == 6
    assert demo_view["summary"]["dq"]["score"] > 0
    assert demo_view["summary"]["concentration"]["views"]["gini"] > 0

    demo_genre = (
        await client.get(path + "/view", params={"source": "demo", "genre": "Tiên Hiệp"})
    ).json()
    assert 0 < demo_genre["summary"]["total"] < 40

    demo_report = await client.get(path + "/report", params={"source": "demo"})
    assert demo_report.status_code == 200
    assert demo_report.text.count("<svg ") == 6
    assert "pgvector sync" in demo_report.text

    assert (await client.get(path + "/snapshot")).status_code == 401


async def test_live_chapter_count_and_missing_fields_without_fanout(
    client, db_session, test_admin, test_book, test_chapter, test_genre
):
    second_genre = Genre(name="Sci-Fi", slug="sci-fi", description="Sci-Fi genre")
    db_session.add(second_genre)
    await db_session.flush()

    test_book.author_id = None
    test_book.synopsis = "  "
    test_book.chapter_count = 3
    test_book.word_count = 0
    db_session.add(test_book)
    # Attach TWO genres to verify M:N bridge does not fan out chapter counts.
    db_session.add(BookGenre(book_id=test_book.id, genre_id=test_genre.id))
    db_session.add(BookGenre(book_id=test_book.id, genre_id=second_genre.id))
    await db_session.commit()

    app.dependency_overrides[get_current_admin] = lambda: test_admin
    try:
        response = await client.get(f"{settings.API_V1_STR}/dashboard/snapshot")
    finally:
        app.dependency_overrides.pop(get_current_admin)

    assert response.status_code == 200
    book, = response.json()["books"]
    assert (book["actual"], book["recorded"]) == (1, 3)
    assert book["chapter_drift"] == 2
    assert sorted(book["genres"]) == ["Fantasy", "Sci-Fi"]
    assert book["issues"] == ["author", "synopsis", "count"]


async def test_index_gap_and_word_drift_detection(
    client, db_session, test_admin, test_book, test_chapter, test_genre
):
    test_book.chapter_count = 2
    test_book.word_count = 5000
    test_chapter.word_count = 1500
    db_session.add(test_book)
    db_session.add(test_chapter)
    db_session.add(BookGenre(book_id=test_book.id, genre_id=test_genre.id))
    # Skip chapter index 2 -> index gap (indexes 1 and 3 for 2 chapters)
    db_session.add(Chapter(
        creator_id=test_admin.id,
        book_id=test_book.id,
        index=3,
        name="Chapter 3",
        word_count=1500,
        published=True,
    ))
    db_session.add(ChapterContent(chapter_id=test_chapter.id, content="Chapter 1 text"))
    await db_session.commit()

    app.dependency_overrides[get_current_admin] = lambda: test_admin
    try:
        response = await client.get(f"{settings.API_V1_STR}/dashboard/snapshot")
    finally:
        app.dependency_overrides.pop(get_current_admin)

    assert response.status_code == 200
    book, = response.json()["books"]
    assert book["actual"] == 2
    assert book["actual_words"] == 3000
    assert book["missing_content_chapters"] == 1
    assert "word_drift" in book["issues"]
    assert "index_gap" in book["issues"]


async def test_public_catalog_excludes_unpublished_books_and_chapters(
    client, db_session, test_book, test_chapter
):
    dashboard_router.public_snapshot = None
    dashboard_router.public_expires = 0.0

    query = catalog_query(public_only=True)
    assert (await db_session.execute(query)).mappings().all() == []
    test_book.published = True
    test_chapter.published = False
    await db_session.commit()
    row, = (await db_session.execute(query)).mappings()
    assert row["actual"] == 0
    test_chapter.published = True
    await db_session.commit()

    response = await client.get(f"{settings.API_V1_STR}/dashboard/public")
    assert response.status_code == 200
    payload = response.json()
    assert payload["source"] == "published"
    assert payload["telemetry"]["books_scanned"] == 1
    book, = payload["books"]
    assert (book["id"], book["actual"], book["missing_content_chapters"]) == (test_book.id, 1, 1)
    assert "genre" in book["issues"]

    html = await client.get(f"{settings.API_V1_STR}/dashboard/report")
    assert html.status_code == 200
    assert html.headers["content-type"].startswith("text/html")
    assert "1 truyện" in html.text
    assert html.text.count("<svg ") == 6
