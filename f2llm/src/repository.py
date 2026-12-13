import numpy as np

from .index import SearchIndex

PUBLISHED = """
    SELECT s.book_id, s.name, s.slug, vector_send(e.embedding) AS embedding
    FROM mytruyen_search.search_book s
    LEFT JOIN mytruyen_search.book_embedding e ON e.book_id=s.book_id
    WHERE s.published
"""


def vector_literal(vector):
    return "[" + ",".join(format(x, ".9g") for x in vector) + "]"


def _put(index, row):
    # pgvector sends two 16-bit integers followed by big-endian floats.
    vector = None if row["embedding"] is None else np.frombuffer(row["embedding"], ">f4", offset=4)
    index.put(row["book_id"], row["name"], row["slug"], vector)


async def load_index(pool) -> SearchIndex:
    index = SearchIndex()
    async with pool.acquire() as con, con.transaction(readonly=True):
        async for row in con.cursor(PUBLISHED, prefetch=1000):
            _put(index, row)
    return index


async def refresh_book(pool, index, book_id):
    """Bring one book up to date after an event. Hidden and deleted books leave the index."""
    row = await pool.fetchrow(PUBLISHED + " AND s.book_id=$1", book_id)
    if row:
        _put(index, row)
    else:
        index.remove(book_id)
