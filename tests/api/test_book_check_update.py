from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlmodel import select

from app.core.config import settings
from app.main import app
from app.models import Book, BookStatus, Chapter
from app.service import book as service_book

BASE = settings.API_V1_STR + "/books"


@pytest.fixture
async def seeded_book(db_session, test_admin):
    statuses = [
        BookStatus(id=1, name="Còn tiếp", slug="con-tiep"),
        BookStatus(id=2, name="Hoàn thành", slug="hoan-thanh"),
    ]
    db_session.add_all(statuses)
    await db_session.commit()

    old_chap_time = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    book = Book(
        id=140643,
        name="Lãng Nhân",
        slug="lang-nhan",
        kind=1,
        sex=1,
        status_id=1,
        synopsis="Old synopsis",
        note="",
        chapter_count=1,
        word_count=1500,
        creator_id=test_admin.id,
        poster={"300": "p.jpg"},
        published=True,
        new_chap_at=old_chap_time,
        last_checked_at=None,
    )
    db_session.add(book)
    await db_session.commit()

    ch1 = Chapter(
        creator_id=test_admin.id,
        book_id=book.id,
        index=1,
        name="Chương 1",
        word_count=1500,
        published=True,
        source_id=None,
    )
    db_session.add(ch1)
    await db_session.commit()
    await db_session.refresh(book)
    return book


def make_source_client(monkeypatch, handler):
    source_client = httpx.AsyncClient(
        base_url="https://source.test/api",
        transport=httpx.MockTransport(handler),
    )
    monkeypatch.setattr(app.state, "source_client", source_client, raising=False)
    return source_client


async def test_check_update_syncs_new_chapters_and_enforces_cooldown(
    client, db_session, seeded_book, monkeypatch
):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.url.path}?{request.url.query.decode()}")
        if request.url.path == f"/api/books/{seeded_book.id}":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": seeded_book.id,
                        "chapter_count": 3,
                        "word_count": 4800,
                        "status": 2,
                        "chapter_per_week": 14,
                        "view_count": 5000,
                        "review_count": 12,
                        "review_score": 4.9,
                        "new_chap_at": "2026-12-18T12:00:00.000000Z",
                    }
                },
            )
        if request.url.path == "/api/chapters":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": 1001, "index": 1, "name": "Chương 1", "word_count": 1500},
                        {"id": 1002, "index": 2, "name": "Chương 2", "word_count": 1600, "published_at": "2026-12-17T10:00:00.000000Z"},
                        {"id": 1003, "index": 3, "name": "Chương 3", "word_count": 1700, "published_at": "2026-12-18T12:00:00.000000Z"},
                    ]
                },
            )
        return httpx.Response(404)

    async with make_source_client(monkeypatch, handler):
        resp = await client.post(f"{BASE}/id/{seeded_book.id}/check-update")
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["status"] == "updated"
        assert data["added_chapters"] == 2
        assert data["chapter_count"] == 3
        assert data["word_count"] == 4800
        assert data["status_name"] == "Hoàn thành"
        assert data["latest_chapter_index"] == 3
        assert data["last_checked_at"] is not None
        assert data["retry_after_seconds"] == 0

        # Immediate second call hits cooldown without touching upstream
        cooldown_resp = await client.post(f"{BASE}/id/{seeded_book.id}/check-update")
        assert cooldown_resp.status_code == 200
        cd = cooldown_resp.json()["data"]
        assert cd["status"] == "cooldown"
        assert cd["added_chapters"] == 0
        assert cd["retry_after_seconds"] > 0

    assert calls == [
        f"/api/books/{seeded_book.id}?",
        f"/api/chapters?filter%5Bbook_id%5D={seeded_book.id}",
    ]

    # Verify chapters inserted and ch1 source_id backfilled
    chapters = (
        await db_session.exec(
            select(Chapter).where(Chapter.book_id == seeded_book.id).order_by(Chapter.index)
        )
    ).all()
    assert [(c.index, c.source_id, c.name) for c in chapters] == [
        (1, 1001, "Chương 1"),
        (2, 1002, "Chương 2"),
        (3, 1003, "Chương 3"),
    ]

    # GET book returns updated last_checked_at and chapter_count
    book_resp = await client.get(f"{BASE}/slug/{seeded_book.slug}")
    assert book_resp.status_code == 200
    book_data = book_resp.json()["data"]
    assert book_data["chapter_count"] == 3
    assert book_data["last_checked_at"] is not None


async def test_check_update_up_to_date_skips_chapter_list_and_keeps_new_chap_at(
    client, db_session, seeded_book, monkeypatch
):
    original_new_chap = seeded_book.new_chap_at
    seeded_book.last_checked_at = datetime.now(timezone.utc) - timedelta(
        seconds=service_book.CHECK_UPDATE_COOLDOWN_SECONDS + 30
    )
    db_session.add(seeded_book)
    await db_session.commit()

    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == f"/api/books/{seeded_book.id}":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": seeded_book.id,
                        "chapter_count": 1,
                        "word_count": 1500,
                        "status": 1,
                        "new_chap_at": "2026-12-01T10:00:00.000000Z",
                    }
                },
            )
        return httpx.Response(500)

    async with make_source_client(monkeypatch, handler):
        resp = await client.post(f"{BASE}/slug/{seeded_book.slug}/check-update")
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["status"] == "up_to_date"
        assert data["added_chapters"] == 0
        assert data["chapter_count"] == 1
        assert data["latest_chapter_index"] == 1
        assert data["new_chap_at"].startswith(original_new_chap.strftime("%Y-%m-%dT%H:%M:%S"))

    assert calls == [f"/api/books/{seeded_book.id}"]


async def test_check_update_handles_unpublished_missing_and_upstream_failure(
    client, db_session, seeded_book, test_admin, monkeypatch
):
    hidden = Book(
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
    db_session.add(hidden)
    await db_session.commit()

    mode = {"response": 503}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(mode["response"])

    async with make_source_client(monkeypatch, handler):
        # Unpublished book -> 404
        assert (await client.post(f"{BASE}/id/{hidden.id}/check-update")).status_code == 404

        # Upstream 503 -> 502 and does NOT set last_checked_at
        err_resp = await client.post(f"{BASE}/id/{seeded_book.id}/check-update")
        assert err_resp.status_code == 502
        await db_session.refresh(seeded_book)
        assert seeded_book.last_checked_at is None

        # Upstream 404 -> 200 not_found_on_source and sets last_checked_at
        mode["response"] = 404
        nf_resp = await client.post(f"{BASE}/id/{seeded_book.id}/check-update")
        assert nf_resp.status_code == 200
        assert nf_resp.json()["data"]["status"] == "not_found_on_source"
        assert nf_resp.json()["data"]["last_checked_at"] is not None
