import asyncio
from datetime import datetime, timezone
from math import ceil
from time import monotonic

import httpx
from fastapi import HTTPException, status

from app.core.config import settings
from app.crud import (
    author as crud_author,
    book as crud_book,
    book_status as crud_book_status,
    genre as crud_genre,
    tag as crud_tag,
)
from app.models import Book
from app.schema.book import (
    BookCheckUpdatePublic,
    BookCreate,
    BookRegister,
    BookUpdate,
    LatestBook,
)
from app.schema.search import Data, Message
from app.schema.response import Pagination
from app.utilities.exceptions.http.exc_400 import http_exc_400_bad_book_request
from app.utilities.exceptions.http.exc_404 import (
    http_exc_404_author_not_found_request,
    http_exc_404_book_not_found_request,
    http_exc_404_genre_not_found,
    http_exc_404_status_not_found_request,
    http_exc_404_tag_not_found_request,
)

async def get_books(session, skip: int, limit: int, sort: str | None = None, **filters) -> tuple[list[Book], Pagination]:
    books = await crud_book.get_books(session, skip, limit, sort, **filters)
    total = await crud_book.get_book_count(session, **filters)
    pagination = Pagination(
        page=(skip // limit) + 1, 
        size=limit, 
        total_items=total, 
        total_pages=(total + limit - 1) // limit
    )
    return books, pagination

LATEST_SECONDS = 30
latest_books: list[LatestBook] = []
latest_loaded_at: float | None = None
latest_lock = asyncio.Lock()

async def get_latest_books(session) -> list[LatestBook]:
    """Each process asks the database once per LATEST_SECONDS, however many readers are waiting."""
    global latest_books, latest_loaded_at
    def fresh():
        return latest_loaded_at is not None and monotonic() - latest_loaded_at < LATEST_SECONDS
    if not fresh():
        async with latest_lock:
            if not fresh():
                latest_books = await crud_book.get_latest_books(session, limit=10)
                latest_loaded_at = monotonic()
    return latest_books

async def create_book(session, creator_id: str, book_register: BookRegister) -> Book:
    existing_book = await crud_book.get_book_by_slug(session, book_register.slug)
    if existing_book:
        raise http_exc_400_bad_book_request(slug=book_register.slug)

    author = await crud_author.get_author_by_id(session, book_register.author_id)
    if not author:
        raise http_exc_404_author_not_found_request(string=book_register.author_id)

    for tag_id in book_register.tag_ids:
        tag = await crud_tag.get_tag_by_id(session, tag_id)
        if not tag:
            raise http_exc_404_tag_not_found_request(string=tag_id)

    book_status = await crud_book_status.get_book_status_by_id(session, book_register.status_id)
    if not book_status:
        raise http_exc_404_status_not_found_request(string=book_register.status_id)

    for genre_id in book_register.genre_ids:
        genre = await crud_genre.get_genre_by_id(session, genre_id)
        if not genre:
            raise http_exc_404_genre_not_found(genre_id=genre_id)

    book_in = BookCreate.model_validate(book_register, update={"creator_id": creator_id})
    db_book = await crud_book.create_book(session, book_in)

    return db_book


async def get_book_by_id(session, book_id: int) -> Book:
    db_book = await crud_book.get_book_by_id(session, book_id)
    if not db_book:
        raise http_exc_404_book_not_found_request(string=book_id)
    return db_book


async def get_book_by_slug(session, slug: str) -> Book:
    db_book = await crud_book.get_book_by_slug(session, slug)
    if not db_book:
        raise http_exc_404_book_not_found_request(string=slug)
    return db_book


async def update_book_by_id(session, book_id: int, book: BookUpdate) -> Book:
    db_book = await get_book_by_id(session, book_id)
    if not db_book:
        raise http_exc_404_book_not_found_request(string=book_id)
    new_book = await crud_book.update_book(session, db_book.id, book)

    return new_book


async def update_book_by_slug(session, slug: str, book: BookUpdate) -> Book:
    db_book = await get_book_by_slug(session, slug)
    if not db_book:
        raise http_exc_404_book_not_found_request(string=slug)
    new_book = await crud_book.update_book(session, db_book.id, book)

    return new_book


async def delete_book_by_id(session, book_id: int) -> None:
    db_book = await get_book_by_id(session, book_id)
    if not db_book:
        raise http_exc_404_book_not_found_request(string=book_id)
    await crud_book.delete_book(session, db_book.id)



async def delete_book_by_slug(session, slug: str) -> None:
    db_book = await get_book_by_slug(session, slug)
    if not db_book:
        raise http_exc_404_book_not_found_request(string=slug)
    await crud_book.delete_book(session, db_book.id)


CHECK_UPDATE_COOLDOWN_SECONDS = 180
_check_update_locks: dict[int, asyncio.Lock] = {}


def _get_book_check_lock(book_id: int) -> asyncio.Lock:
    lock = _check_update_locks.get(book_id)
    if lock is None:
        if len(_check_update_locks) > 4096:
            for stale_id in [k for k, v in _check_update_locks.items() if not v.locked()]:
                _check_update_locks.pop(stale_id, None)
        lock = asyncio.Lock()
        _check_update_locks[book_id] = lock
    return lock


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_upstream_datetime(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        return _as_utc(datetime.fromisoformat(raw))
    except ValueError:
        return None


def _as_int(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_float(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


async def _check_book_update(
    session, source_client: httpx.AsyncClient, db_book: Book
) -> BookCheckUpdatePublic:
    global latest_loaded_at
    if not db_book.published:
        raise http_exc_404_book_not_found_request(string=str(db_book.id))

    lock = _get_book_check_lock(db_book.id)
    async with lock:
        await session.refresh(db_book)
        now = datetime.now(timezone.utc)
        last_checked = _as_utc(db_book.last_checked_at)
        if last_checked is not None:
            elapsed = (now - last_checked).total_seconds()
            if elapsed < CHECK_UPDATE_COOLDOWN_SECONDS:
                _, max_index = await crud_book.get_book_chapter_summary(session, db_book.id)
                return BookCheckUpdatePublic(
                    book_id=db_book.id,
                    status="cooldown",
                    added_chapters=0,
                    chapter_count=db_book.chapter_count,
                    word_count=db_book.word_count,
                    status_name=db_book.status.name if db_book.status else None,
                    new_chap_at=_as_utc(db_book.new_chap_at),
                    last_checked_at=last_checked,
                    latest_chapter_index=max_index,
                    retry_after_seconds=max(1, ceil(CHECK_UPDATE_COOLDOWN_SECONDS - elapsed)),
                )

        try:
            upstream_book_resp = await source_client.get(f"/books/{db_book.id}")
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Failed to check book updates from upstream",
            ) from exc

        if upstream_book_resp.status_code == status.HTTP_404_NOT_FOUND:
            db_book.last_checked_at = now
            session.add(db_book)
            await session.commit()
            await session.refresh(db_book)
            _, max_index = await crud_book.get_book_chapter_summary(session, db_book.id)
            return BookCheckUpdatePublic(
                book_id=db_book.id,
                status="not_found_on_source",
                added_chapters=0,
                chapter_count=db_book.chapter_count,
                word_count=db_book.word_count,
                status_name=db_book.status.name if db_book.status else None,
                new_chap_at=_as_utc(db_book.new_chap_at),
                last_checked_at=_as_utc(db_book.last_checked_at),
                latest_chapter_index=max_index,
                retry_after_seconds=0,
            )

        if upstream_book_resp.status_code != status.HTTP_200_OK:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Failed to check book updates from upstream",
            )

        try:
            book_payload = upstream_book_resp.json()
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Invalid response from upstream book endpoint",
            ) from exc

        upstream_book = book_payload.get("data") if isinstance(book_payload, dict) else None
        if not isinstance(upstream_book, dict):
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Invalid response from upstream book endpoint",
            )

        upstream_chapter_count = _as_int(upstream_book.get("chapter_count"))
        upstream_new_chap_at = _parse_upstream_datetime(upstream_book.get("new_chap_at"))
        local_new_chap_at = _as_utc(db_book.new_chap_at)

        actual_count, max_index = await crud_book.get_book_chapter_summary(session, db_book.id)
        needs_chapter_sync = (
            upstream_chapter_count is None
            or upstream_chapter_count != actual_count
            or upstream_chapter_count != db_book.chapter_count
            or actual_count == 0
            or (
                upstream_new_chap_at is not None
                and (
                    local_new_chap_at is None
                    or (upstream_new_chap_at - local_new_chap_at).total_seconds() > 60
                )
            )
        )

        added_chapters = 0
        if needs_chapter_sync:
            try:
                chapters_resp = await source_client.get(
                    "/chapters", params={"filter[book_id]": db_book.id}
                )
            except httpx.HTTPError as exc:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Failed to fetch chapters from upstream",
                ) from exc

            if chapters_resp.status_code not in (status.HTTP_200_OK, status.HTTP_404_NOT_FOUND):
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Failed to fetch chapters from upstream",
                )

            if chapters_resp.status_code == status.HTTP_200_OK:
                try:
                    chapters_payload = chapters_resp.json()
                except ValueError as exc:
                    raise HTTPException(
                        status_code=status.HTTP_502_BAD_GATEWAY,
                        detail="Invalid response from upstream chapter list",
                    ) from exc

                items = chapters_payload.get("data") if isinstance(chapters_payload, dict) else None
                if not isinstance(items, list):
                    raise HTTPException(
                        status_code=status.HTTP_502_BAD_GATEWAY,
                        detail="Invalid response from upstream chapter list",
                    )

                existing_by_index = await crud_book.get_book_chapter_indices(session, db_book.id)
                to_insert: list[dict] = []
                seen_new_indices: set[int] = set()
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    idx = _as_int(item.get("index"))
                    if idx is None or idx < 1:
                        continue
                    source_id = _as_int(item.get("id"))
                    existing_chapter = existing_by_index.get(idx)
                    if existing_chapter is not None:
                        if existing_chapter.source_id is None and source_id is not None:
                            existing_chapter.source_id = source_id
                            session.add(existing_chapter)
                        continue
                    if idx in seen_new_indices:
                        continue
                    seen_new_indices.add(idx)
                    ch_name = item.get("name")
                    to_insert.append(
                        {
                            "creator_id": db_book.creator_id,
                            "book_id": db_book.id,
                            "source_id": source_id,
                            "name": ch_name if isinstance(ch_name, str) and ch_name.strip() else f"Chương {idx}",
                            "index": idx,
                            "word_count": max(0, _as_int(item.get("word_count")) or 0),
                            "view_count": max(0, _as_int(item.get("view_count")) or 0),
                            "comment_count": 0,
                            "published": True,
                            "created_at": now,
                            "updated_at": now,
                            "published_at": _parse_upstream_datetime(item.get("published_at")),
                        }
                    )

                added_chapters = await crud_book.insert_missing_chapters(session, to_insert)
                actual_count, max_index = await crud_book.get_book_chapter_summary(session, db_book.id)

        # Keep recorded chapter_count aligned with actual DB chapters when synced.
        if actual_count > 0 or upstream_chapter_count == 0:
            db_book.chapter_count = actual_count
        elif upstream_chapter_count is not None:
            db_book.chapter_count = upstream_chapter_count

        upstream_word_count = _as_int(upstream_book.get("word_count"))
        if upstream_word_count is not None and upstream_word_count >= 0:
            db_book.word_count = upstream_word_count

        upstream_status_id = _as_int(upstream_book.get("status"))
        if upstream_status_id is not None and upstream_status_id != db_book.status_id:
            if await crud_book_status.get_book_status_by_id(session, upstream_status_id):
                db_book.status_id = upstream_status_id

        for field_name, upstream_key in (
            ("chapter_per_week", "chapter_per_week"),
            ("view_count", "view_count"),
            ("comment_count", "comment_count"),
            ("review_count", "review_count"),
            ("bookmark_count", "bookmark_count"),
        ):
            val = _as_int(upstream_book.get(upstream_key))
            if val is not None and val >= 0:
                setattr(db_book, field_name, val)

        review_score = _as_float(upstream_book.get("review_score"))
        if review_score is not None and review_score >= 0:
            db_book.average_rating = review_score

        upstream_synopsis = upstream_book.get("synopsis")
        if isinstance(upstream_synopsis, str) and upstream_synopsis.strip() and upstream_synopsis != db_book.synopsis:
            db_book.synopsis = upstream_synopsis

        if added_chapters > 0:
            if upstream_new_chap_at is not None:
                db_book.new_chap_at = (
                    max(upstream_new_chap_at, local_new_chap_at)
                    if local_new_chap_at is not None
                    else upstream_new_chap_at
                )
            else:
                db_book.new_chap_at = now

        db_book.last_checked_at = now
        db_book.updated_at = now
        session.add(db_book)
        await session.commit()
        await session.refresh(db_book)

        if added_chapters > 0:
            latest_loaded_at = None

        status_obj = await crud_book_status.get_book_status_by_id(session, db_book.status_id)
        return BookCheckUpdatePublic(
            book_id=db_book.id,
            status="updated" if added_chapters > 0 else "up_to_date",
            added_chapters=added_chapters,
            chapter_count=db_book.chapter_count,
            word_count=db_book.word_count,
            status_name=status_obj.name if status_obj else None,
            new_chap_at=_as_utc(db_book.new_chap_at),
            last_checked_at=_as_utc(db_book.last_checked_at),
            latest_chapter_index=max_index,
            retry_after_seconds=0,
        )


async def check_book_update_by_id(
    session, source_client: httpx.AsyncClient, book_id: int
) -> BookCheckUpdatePublic:
    db_book = await get_book_by_id(session, book_id)
    return await _check_book_update(session, source_client, db_book)


async def check_book_update_by_slug(
    session, source_client: httpx.AsyncClient, slug: str
) -> BookCheckUpdatePublic:
    db_book = await get_book_by_slug(session, slug)
    return await _check_book_update(session, source_client, db_book)
