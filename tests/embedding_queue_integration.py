"""Exercise real Postgres and RabbitMQ against an empty disposable database."""
import asyncio
import importlib.util
import os
import sys
from contextlib import suppress
from pathlib import Path
from uuid import uuid4

import aio_pika
import asyncpg
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["EMBEDDING_QUEUE"] = f"test.mytruyen.embedding.{uuid4().hex}"
sys.path.insert(0, str(ROOT / "f2llm"))
from src.jobs import QUEUE, run_jobs
from src.repository import load_index, refresh_book

DSN = os.environ["TEST_CATALOG_DSN"]
VECTOR = "[" + ",".join(["1"] * 320) + "]"


def migrate():
    migrations = []
    for name in ("e31f7721a008_embedding_events", "b7d2c94e1f30_search_book"):
        spec = importlib.util.spec_from_file_location(name, ROOT / f"alembic/versions/{name}.py")
        migrations.append(importlib.util.module_from_spec(spec))
        spec.loader.exec_module(migrations[-1])
    with create_engine(DSN).begin() as connection:
        connection.exec_driver_sql("CREATE TABLE author(id integer primary key,name text)")
        connection.exec_driver_sql("CREATE TABLE book(id integer primary key,name text,slug text,synopsis text,published boolean,author_id integer references author)")
        connection.exec_driver_sql((ROOT / "f2llm/deploy/schema.sql").read_text())
        with Operations.context(MigrationContext.configure(connection)):
            for migration in migrations:
                migration.upgrade()


async def check():
    pool = await asyncpg.create_pool(DSN, min_size=1, max_size=4)
    async with pool.acquire() as connection:
        await connection.execute("INSERT INTO author VALUES(1,'Author')")
        tx = connection.transaction()
        await tx.start()
        await connection.execute("INSERT INTO book VALUES(1,'Novel','novel-1','Plot',true,1)")
        assert await pool.fetchval("SELECT count(*) FROM mytruyen_search.embedding_outbox") == 0
        await tx.rollback()
        assert await pool.fetchval("SELECT count(*) FROM mytruyen_search.embedding_outbox") == 0
    await pool.execute("INSERT INTO book VALUES(2,'Novel','novel-2','Plot',false,1)")
    assert await pool.fetchval("SELECT count(*) FROM mytruyen_search.embedding_outbox") == 0
    await pool.execute("UPDATE book SET published=true WHERE id=2")
    await pool.execute("INSERT INTO book VALUES(3,'New','new','Plot',true,1)")
    assert await pool.fetchval("SELECT count(*) FROM mytruyen_search.embedding_outbox") == 2
    calls = []
    def encode(document):
        calls.append(document)
        return VECTOR

    index = await load_index(pool)
    async def refresh(book_id):
        await refresh_book(pool, index, book_id)

    task = asyncio.create_task(run_jobs(pool, encode, refresh, os.environ["RABBITMQ_URL"]))
    async def caught_up():
        for _ in range(100):
            remaining = await pool.fetchval("""
                SELECT count(*) FROM mytruyen_search.source_books s LEFT JOIN mytruyen_search.book_embedding e
                ON e.book_id=s.id WHERE md5(s.document) IS DISTINCT FROM e.content_hash
            """)
            if remaining == 0:
                return
            await asyncio.sleep(0.1)
        raise AssertionError("Worker did not save the expected hashes")
    try:
        await caught_up()
        assert len(calls) == 2
        await pool.execute("UPDATE author SET name='Updated' WHERE id=1")
        await caught_up()
        assert len(calls) == 4
        await pool.execute("UPDATE book SET synopsis='Edited' WHERE id=2")
        await caught_up()
        assert len(calls) == 5
        await pool.execute("UPDATE book SET published=false WHERE id=2")
        await pool.execute("DELETE FROM book WHERE id=3")
        for _ in range(100):
            if not len(index):
                break
            await asyncio.sleep(0.1)
        assert not len(index) and len(calls) == 5
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        async with await aio_pika.connect(os.environ["RABBITMQ_URL"]) as broker:
            channel = await broker.channel()
            await channel.queue_delete(QUEUE, if_unused=True, if_empty=False)
        await pool.close()


if __name__ == "__main__":
    migrate()
    asyncio.run(check())
    print("PASS: commit, rollback, publish, book and author edits, AMQP consumption and vector upsert")
