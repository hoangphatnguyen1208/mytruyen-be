import asyncio
import logging
import os
from functools import lru_cache
from contextlib import asynccontextmanager, suppress

import asyncpg
from fastapi import FastAPI, Query
from encoder import Encoder, INSTRUCTION

CHANGES = """
 SELECT s.id,s.document,md5(s.document) AS digest FROM mytruyen_search.source_books s
 LEFT JOIN mytruyen_search.book_embedding e ON e.book_id=s.id
 WHERE e.content_hash IS DISTINCT FROM md5(s.document) ORDER BY s.id LIMIT 32
"""
UPSERT = """
 INSERT INTO mytruyen_search.book_embedding(book_id,content_hash,embedding)
 SELECT id,$2,$3::text::vector FROM mytruyen_search.source_books WHERE id=$1 AND md5(document)=$2
 ON CONFLICT(book_id) DO UPDATE SET content_hash=excluded.content_hash, embedding=excluded.embedding
"""
VISIBLE = """ FROM mytruyen_search.book_embedding e JOIN public.book b ON b.id=e.book_id WHERE b.published """
def literal(vector):
    return "[" + ",".join(format(x, ".9g") for x in vector) + "]"

async def synchronize(app):
    while True:
        try:
            rows = await app.state.pool.fetch(CHANGES)
            for row in rows:
                vector = await asyncio.to_thread(app.state.encoder.text, row["document"])
                await app.state.pool.execute(UPSERT, row["id"], row["digest"], literal(vector))
            if len(rows) == 32:
                continue
        except Exception:
            logging.exception("Could not refresh catalog embeddings")
        await asyncio.sleep(60)

@asynccontextmanager
async def lifespan(app):
    app.state.encoder = Encoder("/opt/f2/model")
    @lru_cache(maxsize=128)
    def encode_query(term):
        tokens = app.state.encoder.tokenizer.encode(INSTRUCTION + term).ids
        # Reserve an EOS position for pooling, also on long pasted queries.
        return literal(app.state.encoder.batch([tokens[:511] + [tokens[-1]] if len(tokens) > 512 else tokens])[0])
    app.state.encode_query = encode_query
    app.state.lock = asyncio.Lock()
    app.state.pool = await asyncpg.create_pool(os.environ["CATALOG_DSN"].replace("postgresql+asyncpg://","postgresql://"), min_size=1,max_size=6)
    task = asyncio.create_task(synchronize(app))
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        await app.state.pool.close()

app = FastAPI(lifespan=lifespan)

@app.get("/ready")
async def ready():
    await app.state.pool.fetchval("SELECT 1 FROM mytruyen_search.book_embedding LIMIT 1")
    return {"model":"F2LLM-v2-80M","backend":"pgvector"}

@app.get("/rank")
async def rank(query: str = Query(max_length=8192), limit: int = Query(10,ge=1,le=100), page: int = Query(1,ge=1,le=1000000)):
    if not query.strip():
        return {"ids": [], "total": 0}
    async with app.state.lock:
        query_vector = await asyncio.to_thread(app.state.encode_query, query.strip())
    async with app.state.pool.acquire() as con, con.transaction(isolation="repeatable_read",readonly=True):
        rows = await con.fetch("SELECT e.book_id" + VISIBLE + "ORDER BY e.embedding <=> $1::text::vector,e.book_id LIMIT $2 OFFSET $3", query_vector,limit,(page-1)*limit)
        total = await con.fetchval("SELECT count(*)" + VISIBLE)
    return {"ids":[r["book_id"] for r in rows],"total":total}
