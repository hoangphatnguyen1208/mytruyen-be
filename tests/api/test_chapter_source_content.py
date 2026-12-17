import httpx
import pytest
from sqlmodel import select

from app.api.deps import get_current_admin
from app.core.config import settings
from app.main import app
from app.models import Book, Chapter

BASE = settings.API_V1_STR + "/chapters"


@pytest.fixture
async def published_book_with_chapters(db_session, test_admin):
    book = Book(
        id=140643,
        name="Lãng Nhân",
        slug="lang-nhan",
        kind=1,
        sex=1,
        status_id=1,
        synopsis="Synopsis",
        note="",
        creator_id=test_admin.id,
        poster={"300": "p.jpg"},
        published=True,
    )
    db_session.add(book)
    await db_session.commit()

    chapters = [
        Chapter(
            creator_id=test_admin.id,
            book_id=book.id,
            index=1,
            name="Chương 1: Mở đầu",
            word_count=1500,
            published=True,
            source_id=None,
        ),
        Chapter(
            creator_id=test_admin.id,
            book_id=book.id,
            index=2,
            name="Chương 2: Tiếp theo",
            word_count=1600,
            published=True,
            source_id=None,
        ),
        Chapter(
            creator_id=test_admin.id,
            book_id=book.id,
            index=3,
            name="Chương 3: Bản nháp",
            word_count=1200,
            published=False,
            source_id=None,
        ),
        Chapter(
            creator_id=test_admin.id,
            book_id=book.id,
            index=4,
            name="Chương 4: Kết thúc",
            word_count=1700,
            published=True,
            source_id=None,
        ),
    ]
    db_session.add_all(chapters)
    await db_session.commit()
    for ch in chapters:
        await db_session.refresh(ch)
    return book, chapters


def make_source_client(monkeypatch, handler):
    source_client = httpx.AsyncClient(
        base_url="https://source.test/api",
        transport=httpx.MockTransport(handler),
    )
    monkeypatch.setattr(app.state, "source_client", source_client, raising=False)
    return source_client


async def test_create_and_update_chapter_source_id(
    client, db_session, published_book_with_chapters, test_admin
):
    book, _ = published_book_with_chapters
    app.dependency_overrides[get_current_admin] = lambda: test_admin

    resp = await client.post(
        f"{BASE}/id/{book.id}",
        json={
            "index": 10,
            "name": "Chương 10",
            "word_count": 1800,
            "published": True,
            "source_id": 22204599,
        },
    )
    assert resp.status_code == 201

    get_resp = await client.get(f"{BASE}/id/{book.id}/10")
    assert get_resp.status_code == 200
    chapter_data = get_resp.json()["data"]
    assert chapter_data["source_id"] == 22204599

    # Backwards compatible without source_id
    resp_no_src = await client.post(
        f"{BASE}/id/{book.id}",
        json={
            "index": 11,
            "name": "Chương 11",
            "word_count": 1400,
            "published": True,
        },
    )
    assert resp_no_src.status_code == 201
    ch11 = (await client.get(f"{BASE}/id/{book.id}/11")).json()["data"]
    assert ch11["source_id"] is None

    # Update source_id via PATCH
    patch_resp = await client.patch(
        f"{BASE}/id/{ch11['id']}",
        json={"source_id": 22204600},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["data"]["source_id"] == 22204600


async def test_source_content_lazily_resolves_backfills_and_returns_raw_ciphertext(
    client, db_session, published_book_with_chapters, monkeypatch
):
    book, _ = published_book_with_chapters
    calls: list[str] = []
    raw_cipher_1 = "RAW_ENCRYPTED_PAYLOAD_CHAPTER_1_NOT_DECRYPTED"
    raw_cipher_2 = "RAW_ENCRYPTED_PAYLOAD_CHAPTER_2_NOT_DECRYPTED"

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.url.path}?{request.url.query.decode()}")
        if request.url.path == "/api/chapters":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": 22204525, "index": 1},
                        {"id": 22204526, "index": 2},
                        {"id": 22204528, "index": 4},
                    ]
                },
            )
        if request.url.path == "/api/chapters/22204525":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": 22204525,
                        "content": raw_cipher_1,
                        "is_locked": None,
                        "unlock_price": 0,
                    }
                },
            )
        if request.url.path == "/api/chapters/22204526":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": 22204526,
                        "content": raw_cipher_2,
                        "is_locked": False,
                        "unlock_price": 0,
                    }
                },
            )
        return httpx.Response(404)

    async with make_source_client(monkeypatch, handler):
        # First call resolves via filter[book_id] and backfills all chapters of book
        resp1 = await client.get(f"{BASE}/source-content/id/{book.id}/1")
        assert resp1.status_code == 200
        assert resp1.headers["Cache-Control"] == "public, max-age=300"
        data1 = resp1.json()["data"]
        assert data1["source_id"] == 22204525
        assert data1["encrypted_content"] == raw_cipher_1
        assert data1["encryption"] == "metruyencv-api-v1"
        assert data1["is_locked"] is False
        assert data1["unlock_price"] == 0
        assert data1["prev_index"] is None
        assert data1["next_index"] == 2

        # Second call for chapter 2 must NOT re-fetch /chapters?filter[book_id]=...
        resp2 = await client.get(f"{BASE}/source-content/id/{book.id}/2")
        assert resp2.status_code == 200
        data2 = resp2.json()["data"]
        assert data2["source_id"] == 22204526
        assert data2["encrypted_content"] == raw_cipher_2
        assert data2["prev_index"] == 1
        # Chapter 3 is unpublished so next_index skips to 4
        assert data2["next_index"] == 4

    assert calls == [
        f"/api/chapters?filter%5Bbook_id%5D={book.id}",
        "/api/chapters/22204525?",
        "/api/chapters/22204526?",
    ]

    # Verify DB rows were backfilled
    rows = (
        await db_session.exec(
            select(Chapter).where(Chapter.book_id == book.id).order_by(Chapter.index)
        )
    ).all()
    assert [(r.index, r.source_id) for r in rows] == [
        (1, 22204525),
        (2, 22204526),
        (3, None),
        (4, 22204528),
    ]


async def test_source_content_by_slug_and_unpublished_guard(
    client, db_session, published_book_with_chapters, test_admin, monkeypatch
):
    book, chapters = published_book_with_chapters
    chapters[0].source_id = 22204525
    db_session.add(chapters[0])

    hidden_book = Book(
        id=999999,
        name="Ẩn",
        slug="hidden-book",
        kind=1,
        sex=1,
        status_id=1,
        synopsis="",
        note="",
        creator_id=test_admin.id,
        poster={},
        published=False,
    )
    db_session.add(hidden_book)
    await db_session.commit()
    db_session.add(
        Chapter(
            creator_id=test_admin.id,
            book_id=hidden_book.id,
            index=1,
            name="Ẩn 1",
            word_count=100,
            published=True,
            source_id=12345,
        )
    )
    await db_session.commit()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/chapters/22204525":
            return httpx.Response(200, json={"data": {"content": "CIPHER_SLUG", "is_locked": False}})
        return httpx.Response(404)

    async with make_source_client(monkeypatch, handler):
        ok_resp = await client.get(f"{BASE}/source-content/slug/{book.slug}/1")
        assert ok_resp.status_code == 200
        assert ok_resp.json()["data"]["encrypted_content"] == "CIPHER_SLUG"

        # Unpublished chapter -> 404
        unpub_ch = await client.get(f"{BASE}/source-content/slug/{book.slug}/3")
        assert unpub_ch.status_code == 404

        # Unpublished book -> 404
        unpub_book = await client.get(f"{BASE}/source-content/id/{hidden_book.id}/1")
        assert unpub_book.status_code == 404


async def test_source_content_locked_and_upstream_errors(
    client, db_session, published_book_with_chapters, monkeypatch
):
    book, chapters = published_book_with_chapters
    chapters[0].source_id = 22204525
    chapters[1].source_id = 22204526
    chapters[3].source_id = 22204528
    db_session.add_all([chapters[0], chapters[1], chapters[3]])
    await db_session.commit()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/chapters/22204525":
            return httpx.Response(
                200,
                json={"data": {"content": "", "is_locked": True, "unlock_price": 400}},
            )
        if request.url.path == "/api/chapters/22204526":
            return httpx.Response(404)
        if request.url.path == "/api/chapters/22204528":
            return httpx.Response(503)
        return httpx.Response(500)

    async with make_source_client(monkeypatch, handler):
        locked_resp = await client.get(f"{BASE}/source-content/id/{book.id}/1")
        assert locked_resp.status_code == 200
        locked_data = locked_resp.json()["data"]
        assert locked_data["is_locked"] is True
        assert locked_data["unlock_price"] == 400
        assert locked_data["encrypted_content"] is None

        not_found_resp = await client.get(f"{BASE}/source-content/id/{book.id}/2")
        assert not_found_resp.status_code == 404

        upstream_err_resp = await client.get(f"{BASE}/source-content/id/{book.id}/4")
        assert upstream_err_resp.status_code == 502
