"""Relay committed book events to RabbitMQ and consume embedding jobs."""
import asyncio
import json
import logging
import os

import aio_pika

QUEUE = os.getenv("EMBEDDING_QUEUE", "mytruyen.embedding.books")
PENDING = """
    SELECT event_id,book_id,priority FROM mytruyen_search.embedding_outbox
    ORDER BY priority DESC,event_id LIMIT 64
"""
CHANGED_BOOK = """
    SELECT s.document, md5(s.document) AS digest
    FROM mytruyen_search.source_books s
    LEFT JOIN mytruyen_search.book_embedding e ON e.book_id=s.id
    WHERE s.id=$1 AND e.content_hash IS DISTINCT FROM md5(s.document)
"""
UPSERT = """
    INSERT INTO mytruyen_search.book_embedding(book_id,content_hash,embedding)
    SELECT id,$2,$3::text::vector FROM mytruyen_search.source_books
    WHERE id=$1 AND md5(document)=$2
    ON CONFLICT(book_id) DO UPDATE
    SET content_hash=excluded.content_hash, embedding=excluded.embedding
"""


async def publish_events(pool, channel):
    while True:
        rows = await pool.fetch(PENDING)
        if not rows:
            await asyncio.sleep(0.5)
            continue
        for row in rows:
            message = aio_pika.Message(
                json.dumps({"book_id": row["book_id"]}).encode(),
                content_type="application/json",
                message_id=str(row["event_id"]),
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                priority=row["priority"],
            )
            await channel.default_exchange.publish(message, routing_key=QUEUE, mandatory=True, timeout=10)
            await pool.execute("DELETE FROM mytruyen_search.embedding_outbox WHERE event_id=$1", row["event_id"])


async def consume_events(pool, encode, refresh, queue):
    async with queue.iterator() as messages:
        async for message in messages:
            try:
                book_id = json.loads(message.body)["book_id"]
                if type(book_id) is not int or not -(2**31) <= book_id < 2**31:
                    raise ValueError("invalid book_id")
            except (ValueError, TypeError, KeyError):
                logging.warning("Discarding malformed embedding job %s", message.message_id)
                await message.reject(requeue=False)
                continue
            async with message.process(requeue=True):
                row = await pool.fetchrow(CHANGED_BOOK, book_id)
                if row:
                    vector = await asyncio.to_thread(encode, row["document"])
                    await pool.execute(UPSERT, book_id, row["digest"], vector)
                await refresh(book_id)


async def run_jobs(pool, encode, refresh, broker_url):
    while True:
        try:
            async with await aio_pika.connect(broker_url, timeout=10) as connection:
                publisher = await connection.channel(publisher_confirms=True, on_return_raises=True)
                consumer = await connection.channel()
                await consumer.set_qos(prefetch_count=1)
                queue = await consumer.declare_queue(QUEUE, durable=True, arguments={"x-max-priority": 1})
                async with asyncio.TaskGroup() as tasks:
                    tasks.create_task(publish_events(pool, publisher))
                    await consume_events(pool, encode, refresh, queue)
                    raise ConnectionError("Embedding consumer stopped")
        except Exception:
            logging.exception("Embedding queue interrupted; reconnecting in 3 seconds")
            await asyncio.sleep(3)
