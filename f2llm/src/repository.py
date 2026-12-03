VISIBLE = """
    FROM mytruyen_search.book_embedding e
    WHERE e.book_id NOT IN (SELECT id FROM public.book WHERE published IS NOT TRUE)
"""


def vector_literal(vector):
    return "[" + ",".join(format(x, ".9g") for x in vector) + "]"


async def ranked_books(pool, query_vector, page, limit):
    async with pool.acquire() as con, con.transaction(isolation="repeatable_read", readonly=True):
        rows = await con.fetch(
            "SELECT e.book_id " + VISIBLE +
            " ORDER BY e.embedding <=> $1::text::vector, e.book_id LIMIT $2 OFFSET $3",
            query_vector, limit, (page - 1) * limit,
        )
        total = await con.fetchval("SELECT count(*) " + VISIBLE)
    return {"ids": [row["book_id"] for row in rows], "total": total}
