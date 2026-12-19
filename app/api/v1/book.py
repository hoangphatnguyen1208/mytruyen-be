from typing import Annotated

from fastapi import APIRouter, Query, Response as HTTPResponse, status
from time import perf_counter
from app.api.deps import SessionDep, CurrentAdmin, ClientDep, SourceClientDep

from app.crud import book as crud_book
from app.service import book as service_book

from app.schema.book import (
    BookCheckUpdatePublic,
    BookPublic,
    BookRegister,
    BookUpdate,
    LatestBook,
)
from app.schema.response import Response, ResponseList, ResponsePage

router = APIRouter(prefix="/books", tags=["book"])

@router.post("", response_model=Response[BookPublic], status_code=status.HTTP_201_CREATED)
async def create_book(session: SessionDep, current_admin: CurrentAdmin, book_register: BookRegister):
    db_book = await service_book.create_book(session, str(current_admin.id), book_register)
    return Response(status_code=201, success=True, message="Book created successfully", data=db_book)

@router.get("", response_model=ResponsePage[BookPublic])
async def get_books(
    session: SessionDep,
    response: HTTPResponse,
    page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
    status: int | None = None,
    genre: Annotated[str | None, Query(max_length=100, description="Genre slug")] = None,
    sex: Annotated[int | None, Query(description="1: for male readers, 2: for female readers")] = None,
    min_chapters: Annotated[int | None, Query(ge=0)] = None,
    max_chapters: Annotated[int | None, Query(ge=0)] = None,
    sort: Annotated[str | None, Query(pattern=f"^-?({'|'.join(crud_book.SORTS)})$",
                                      description="Prefix with - for descending")] = None,
):
    skip = (page - 1) * limit
    start = perf_counter()
    db_books, pagination = await service_book.get_books(
        session=session,
        skip=skip,
        limit=limit,
        sort=sort,
        status=status,
        genre=genre,
        sex=sex,
        min_chapters=min_chapters,
        max_chapters=max_chapters,
    )
    response.headers["Server-Timing"] = f"catalog-db;dur={(perf_counter()-start)*1000:.1f}"
    return ResponsePage(status_code=200, success=True, message="Books retrieved successfully", data=db_books, pagination=pagination)

@router.get("/latest", response_model=ResponseList[LatestBook])
async def get_latest_books(session: SessionDep, response: HTTPResponse):
    books = await service_book.get_latest_books(session)
    response.headers["Cache-Control"] = f"public, max-age={service_book.LATEST_SECONDS}"
    return ResponseList(status_code=200, success=True, message="Latest books retrieved successfully", data=books)

@router.get("/id/{book_id}", response_model=Response[BookPublic])
async def get_book_by_id(book_id: int, session: SessionDep):
    db_book = await service_book.get_book_by_id(session, book_id)
    return Response(status_code=200, success=True, message="Book retrieved successfully", data=db_book)

@router.patch("/id/{book_id}", response_model=Response[BookPublic])
async def update_book( book_id: int, session: SessionDep, current_admin: CurrentAdmin, book: BookUpdate):
    updated_book = await service_book.update_book_by_id(session, book_id, book)
    return Response(status_code=200, success=True, message="Book updated successfully", data=updated_book)

@router.delete("/id/{book_id}", response_model=Response[None])
async def delete_book(book_id: int, session: SessionDep, current_admin: CurrentAdmin):
    await service_book.delete_book_by_id(session, book_id)
    return Response(status_code=200, success=True, message="Book deleted successfully", data=None)

@router.post("/id/{book_id}/check-update", response_model=Response[BookCheckUpdatePublic])
async def check_book_update_by_id(
    book_id: int, session: SessionDep, source_client: SourceClientDep
):
    result = await service_book.check_book_update_by_id(session, source_client, book_id)
    return Response(status_code=200, success=True, message="Book update check completed", data=result)

@router.get("/slug/{slug}", response_model=Response[BookPublic])
async def get_book_by_slug(slug: str, session: SessionDep):
    db_book = await service_book.get_book_by_slug(session, slug)
    return Response(status_code=200, success=True, message="Book retrieved successfully", data=db_book)

@router.post("/slug/{slug}/check-update", response_model=Response[BookCheckUpdatePublic])
async def check_book_update_by_slug(
    slug: str, session: SessionDep, source_client: SourceClientDep
):
    result = await service_book.check_book_update_by_slug(session, source_client, slug)
    return Response(status_code=200, success=True, message="Book update check completed", data=result)

@router.patch("/slug/{slug}", response_model=Response[BookPublic])
async def update_book(slug: str, session: SessionDep, current_admin: CurrentAdmin, book: BookUpdate):
    updated_book = await service_book.update_book_by_slug(session, slug, book)
    return Response(status_code=200, success=True, message="Book updated successfully", data=updated_book)

@router.delete("/slug/{slug}", response_model=Response[None])
async def delete_book(slug: str, session: SessionDep, current_admin: CurrentAdmin):
    await service_book.delete_book_by_slug(session, slug)
    return Response(status_code=200, success=True, message="Book deleted successfully", data=None)

@router.get("/topboxes")
async def get_top_boxes(client: ClientDep, session: SessionDep, kind: int, limit: int):
    res = await client.get(f"https://backend.metruyencv.com/api/topboxes?filter%5Btopboxable.kind%5D={kind}&limit={limit}") 
    return res.json()
