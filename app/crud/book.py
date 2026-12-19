from datetime import datetime, timezone

from sqlmodel.ext.asyncio.session import AsyncSession
from sqlmodel import func, select
from sqlalchemy import case
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import selectinload

from app.models import Author, Book, BookGenre, Chapter, Genre, Tag
from app.schema.book import BookCreate, BookUpdate, LatestBook

async def create_book(session: AsyncSession, book_create: BookCreate) -> Book:
    db_book = Book.model_validate(book_create)
    session.add(db_book)
    await session.flush()
    await session.refresh(db_book)
    if book_create.genre_ids:
        genres = await session.exec(select(Genre).where(Genre.id.in_(book_create.genre_ids)))
        db_book.genres = genres.all()
        session.add(db_book)
    
    if book_create.tag_ids:
        tags = await session.exec(select(Tag).where(Tag.id.in_(book_create.tag_ids)))
        db_book.tags = tags.all()
        session.add(db_book)
    await session.commit()
    await session.refresh(db_book)
    return db_book

# A single 5-star review should not outrank hundreds of good ones, so ratings are pulled
# towards the catalog average (4.7) as if every rated book had 10 more average reviews.
RATING = case(
    (Book.average_rating > 0, (Book.average_rating * Book.review_count + 4.7 * 10) / (Book.review_count + 10)),
    else_=0,
)
SORTS = {
    "rating": RATING,
    **{name: getattr(Book, name) for name in (
        "name", "created_at", "updated_at", "published_at", "new_chap_at", "chapter_count", "chapter_per_week",
        "word_count", "view_count", "comment_count", "review_count", "bookmark_count", "average_rating")},
}

def book_conditions(
    status: int | None = None,
    genre: str | None = None,
    sex: int | None = None,
    min_chapters: int | None = None,
    max_chapters: int | None = None,
) -> list:
    conditions = [Book.published]
    if status is not None:
        conditions.append(Book.status_id == status)
    if genre:
        # A subquery keeps one row per book, whatever number of genres it has.
        conditions.append(Book.id.in_(
            select(BookGenre.book_id).join(Genre, Genre.id == BookGenre.genre_id).where(Genre.slug == genre)))
    if sex is not None:
        conditions.append(Book.sex == sex)
    if min_chapters is not None:
        conditions.append(Book.chapter_count >= min_chapters)
    if max_chapters is not None:
        conditions.append(Book.chapter_count <= max_chapters)
    return conditions

async def get_book_count(session: AsyncSession, **filters) -> int:
    result = await session.exec(select(func.count()).select_from(Book).where(*book_conditions(**filters)))
    return result.first()

async def get_books(
    session: AsyncSession, skip: int = 0, limit: int = 10, sort: str | None = None, **filters
) -> list[Book]:
    """`sort` is a key of SORTS, with a leading "-" for descending."""
    statement = select(Book).where(*book_conditions(**filters))
    if sort:
        column = SORTS[sort.removeprefix("-")]
        statement = statement.order_by(column.desc() if sort.startswith("-") else column.asc())
    # Ties need a fixed order, or a book can appear on two pages.
    statement = statement.order_by(Book.id.desc()).offset(skip).limit(limit)
    books = await session.exec(statement)
    return books.all()

async def get_latest_books(session: AsyncSession, limit: int) -> list[LatestBook]:
    genre = (select(func.min(Genre.name)).join(BookGenre, BookGenre.genre_id == Genre.id)
             .where(BookGenre.book_id == Book.id).correlate(Book).scalar_subquery())
    rows = await session.exec(
        select(Book.id, Book.name, Book.slug, Author.name.label("author"), genre.label("genre"),
               Book.chapter_count, Book.new_chap_at)
        .join(Author, Author.id == Book.author_id, isouter=True)
        .where(Book.published)
        .order_by(Book.new_chap_at.desc(), Book.id.desc())
        .limit(limit)
    )
    return [LatestBook.model_validate(row._mapping) for row in rows]

async def get_book_by_id(session: AsyncSession, book_id: int) -> Book | None:
    book = await session.exec(select(Book).where(Book.id == book_id))
    return book.first()

async def get_book_by_ids(session: AsyncSession, book_ids: list[int]) -> list[Book]:
    books = await session.exec(select(Book).where(Book.id.in_(book_ids)))
    return books.all()

async def get_book_by_slug(session: AsyncSession, slug: str) -> Book | None:
    statement = select(Book).where(Book.slug == slug)
    books = await session.exec(statement)
    return books.first()

async def update_book(session: AsyncSession, book_id: int, book: BookUpdate) -> Book:
    book_data = book.model_dump()
    book_data = {k: v for k, v in book_data.items() if k in book.model_fields_set}
    current_book = await get_book_by_id(session, book_id)
    if "last_checked_at" not in book_data:
        book_data["last_checked_at"] = datetime.now(timezone.utc)
    current_book.sqlmodel_update(book_data)
    if 'genre_ids' in book_data:
        genres = await session.exec(select(Genre).where(Genre.id.in_(book_data['genre_ids'])))
        current_book.genres = genres.all()
    if 'tag_ids' in book_data:
        tags = await session.exec(select(Tag).where(Tag.id.in_(book_data['tag_ids'])))
        current_book.tags = tags.all()
    session.add(current_book)
    await session.commit()
    await session.refresh(current_book)
    return current_book


async def get_book_chapter_summary(
    session: AsyncSession, book_id: int
) -> tuple[int, int | None]:
    result = await session.exec(
        select(func.count(Chapter.id), func.max(Chapter.index)).where(
            Chapter.book_id == book_id
        )
    )
    count, max_index = result.one()
    return int(count or 0), int(max_index) if max_index is not None else None


async def get_book_chapter_indices(
    session: AsyncSession, book_id: int
) -> dict[int, Chapter]:
    result = await session.exec(select(Chapter).where(Chapter.book_id == book_id))
    return {chapter.index: chapter for chapter in result.all()}


async def insert_missing_chapters(
    session: AsyncSession, rows: list[dict]
) -> int:
    if not rows:
        return 0
    bind = session.get_bind()
    dialect_name = bind.dialect.name if bind is not None else ""
    inserted = 0
    batch_size = 500
    for start in range(0, len(rows), batch_size):
        batch = rows[start : start + batch_size]
        if dialect_name == "postgresql":
            stmt = (
                postgresql.insert(Chapter)
                .values(batch)
                .on_conflict_do_nothing(index_elements=["book_id", "index"])
            )
            res = await session.exec(stmt)
            inserted += int(res.rowcount or 0)
        elif dialect_name == "sqlite":
            stmt = (
                sqlite.insert(Chapter)
                .values(batch)
                .on_conflict_do_nothing(index_elements=["book_id", "index"])
            )
            res = await session.exec(stmt)
            inserted += int(res.rowcount or 0)
        else:
            for row in batch:
                session.add(Chapter(**row))
            inserted += len(batch)
    return inserted

async def delete_book(session: AsyncSession, book_id: int) -> bool:
    book = await get_book_by_id(session, book_id)
    await session.delete(book)
    await session.commit()
    return True