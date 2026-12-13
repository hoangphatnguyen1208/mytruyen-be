import numpy as np
import pytest

from src.index import DIMENSIONS, SearchIndex, typos

BOOKS = {
    1: ("Toàn Chức Pháp Sư Dị Bản", "toan-chuc-phap-su-di-ban"),
    2: ("Toàn Chức Pháp Sư", "toan-chuc-phap-su-1"),
    3: ("Ta Ở Toàn Chức Pháp Sư", "ta-o-toan-chuc-phap-su"),
    5: ("Pháp Sư", "phap-su"),
    6: ("Nhất Tiên", "nhat-tien"),
    7: ("Nhất Tiền", "nhat-tien-2"),
    8: ("Tên Mới: 100%", "slug-cu"),
    9: ("Súng Miền Tây", "sung-mien-tay"),
    10: ("Sủng Mị", "sung-mi"),
}


def vector(*values):
    result = np.zeros(DIMENSIONS, np.float32)
    result[:len(values)] = values
    return result / np.linalg.norm(result)


@pytest.fixture
def index():
    index = SearchIndex()
    for book_id, (name, slug) in BOOKS.items():
        index.put(book_id, name, slug, vector(1, book_id))
    return index


@pytest.mark.parametrize("query", [
    "Toàn Chức Pháp Sư", "toàn chức pháp sư", "toan chuc phap su", "  TOÀN CHỨC, PHÁP SƯ! ", "toàn chức phap su",
])
def test_same_title_is_first_however_it_is_typed(index, query):
    assert index.by_title(query) == [2, 1, 3]


def test_last_word_may_be_incomplete_but_not_the_first(index):
    assert set(index.by_title("toàn chức ph")) == {1, 2, 3} and index.by_title("toàn chức ph")[0] == 2
    assert index.by_title("hức pháp") == []


def test_typed_accents_are_respected(index):
    assert index.by_title("tiên") == [6]
    assert index.by_title("tien") == [6, 7]
    assert index.by_title("sủng mị") == [10]


def test_old_slug_and_special_characters(index):
    assert index.by_title("slug cu") == [8] and index.by_title("tên mới 100") == [8]
    for query in ("%", "_", "???", "", "thiếu niên mất tu vi gặp sư phụ"):
        assert index.leading(query) == []


@pytest.mark.parametrize("query", ["toan chuc pahp su", "toàn chức pháo sư", "toan chc phap su", "toan chuc phapp su"])
def test_misspelled_title_is_found(index, query):
    assert index.by_title(query) == [] and index.leading(query)[0] == 2


def test_typos_counts_edits_against_whole_words():
    assert typos("toan chuc phap su di ban", "chuc pahp", 1) == 1
    assert typos("toan chuc phap su", "toan chuc phap su", 2) == 0
    assert typos("toan chuc phap su", "kiem lai", 1) is None
    assert typos("abcdef", "cde", 0) is None


def test_pages_have_no_gaps_or_repeats(index):
    query_vector = vector(1, 4)
    by_meaning = index.page([], query_vector, 0, 100)["ids"]
    assert sorted(by_meaning) == sorted(BOOKS)
    leading = index.leading("toan chuc phap su")
    expected = leading + [i for i in by_meaning if i not in leading]
    for limit in (1, 2, 3, 4, 20):
        pages = [index.page(leading, query_vector, start, limit) for start in range(0, 12, limit)]
        assert [i for page in pages for i in page["ids"]] == expected
        assert {page["total"] for page in pages} == {len(BOOKS)}


def test_meaning_matches_exact_cosine_order_with_ties_by_id():
    rng = np.random.default_rng(1)
    vectors = rng.normal(size=(1500, DIMENSIONS)).astype(np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    vectors[7] = vectors[900]
    index = SearchIndex()
    for i in rng.permutation(1500):
        index.put(int(i), f"t{i}", f"t{i}", vectors[i])
    scores = vectors @ vectors[900]
    assert index.page([], vectors[900], 0, 50)["ids"] == sorted(range(1500), key=lambda i: (-scores[i], i))[:50]


def test_updates_and_removals(index):
    index.put(2, "Đổi Tên", "doi-ten", None)
    assert index.by_title("doi ten") == [2] and 2 not in index.by_title("toan chuc phap su")
    # A book waiting for its embedding is found by title only.
    assert index.page([], vector(1), 0, 100)["total"] == len(BOOKS) - 1
    for book_id in (1, 10, 5, 999):
        index.remove(book_id)
    assert index.by_title("toan chuc phap su") == [3] and index.by_title("nhat tien") == [6, 7]
    assert sorted(index.page([2], vector(1), 0, 100)["ids"]) == [2, 3, 6, 7, 8, 9]
    stale = index.by_title("nhat tien")
    index.remove(6)
    assert index.page(stale, vector(1), 0, 1)["ids"] == [7]
    for book_id in list(index.rows):
        index.remove(book_id)
    assert index.leading("nhat tien") == [] and index.page([], vector(1), 0, 5) == {"ids": [], "total": 0}
