import pytest

from app.core.config import settings
from app.models import Book, BookGenre, BookStatus, Genre

PATH = settings.API_V1_STR + "/books"


@pytest.fixture
async def books(db_session, test_admin):
    db_session.add_all([BookStatus(id=1, name="Còn tiếp", slug="con-tiep"), BookStatus(id=2, name="Hoàn thành", slug="hoan-thanh"),
                        Genre(id=1, name="Tiên Hiệp", slug="tien-hiep"), Genre(id=2, name="Đô Thị", slug="do-thi")])
    # id: status, sex, chapters, rating, reviews, genres
    rows = {1: (1, 1, 50, 5.0, 1, [1]), 2: (2, 1, 500, 4.9, 200, [1, 2]), 3: (2, 2, 500, 0, 0, [2]),
            4: (1, 2, 1500, 3.0, 40, [2]), 5: (2, 1, 500, 5.0, 900, [1])}
    for book_id, (status, sex, chapters, rating, reviews, genres) in rows.items():
        db_session.add(Book(id=book_id, name=f"B{book_id}", slug=f"b{book_id}", kind=1, sex=sex, status_id=status,
                            chapter_count=chapters, average_rating=rating, review_count=reviews, synopsis="", note="",
                            creator_id=test_admin.id, poster={}, published=book_id != 5))
        db_session.add_all(BookGenre(book_id=book_id, genre_id=genre) for genre in genres)
    await db_session.commit()


@pytest.mark.parametrize("params, expected", [
    ({}, [4, 3, 2, 1]),  # the unpublished book 5 is never listed
    ({"status": 2}, [3, 2]),
    ({"genre": "tien-hiep"}, [2, 1]),
    ({"genre": "do-thi", "sex": 2}, [4, 3]),
    ({"genre": "khong-co"}, []),
    ({"min_chapters": 500}, [4, 3, 2]),
    ({"min_chapters": 100, "max_chapters": 1000}, [3, 2]),
    ({"sort": "chapter_count"}, [1, 3, 2, 4]),
    ({"sort": "-chapter_count"}, [4, 3, 2, 1]),
    # 4.9 from 200 readers beats 5.0 from one, and unrated books come last.
    ({"sort": "-rating"}, [2, 1, 4, 3]),
    ({"sort": "-average_rating"}, [1, 2, 4, 3]),
])
async def test_filters_and_sorting(client, books, params, expected):
    response = await client.get(PATH, params=params)
    assert response.status_code == 200
    assert [book["id"] for book in response.json()["data"]] == expected
    assert response.json()["pagination"]["total_items"] == len(expected)


async def test_pages_do_not_repeat_books_with_equal_values(client, books):
    ids = []
    for page in (1, 2, 3, 4):
        response = await client.get(PATH, params={"sort": "-view_count", "limit": 1, "page": page})
        ids += [book["id"] for book in response.json()["data"]]
    assert ids == [4, 3, 2, 1]


@pytest.mark.parametrize("params", [{"sort": "creator_id"}, {"sort": "metadata"}, {"page": 0}, {"limit": 0},
                                    {"limit": 1000}, {"min_chapters": -1}])
async def test_invalid_parameters_are_rejected(client, books, params):
    assert (await client.get(PATH, params=params)).status_code == 422
