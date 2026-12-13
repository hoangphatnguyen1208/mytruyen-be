import asyncio
from functools import lru_cache
from contextlib import asynccontextmanager, suppress

import asyncpg
from fastapi import FastAPI
from .api import router
from .repository import load_index, refresh_book, vector_literal
from .config import Settings
from .encoder import Encoder, INSTRUCTION
from .jobs import run_jobs

@asynccontextmanager
async def lifespan(app):
    settings = Settings.from_env()
    app.state.encoder = Encoder(settings.model_dir)
    @lru_cache(maxsize=128)
    def encode_query(term):
        tokens = app.state.encoder.tokenizer.encode(INSTRUCTION + term).ids
        # Reserve an EOS position for pooling, also on long pasted queries.
        return app.state.encoder.batch([tokens[:511] + [tokens[-1]] if len(tokens) > 512 else tokens])[0]
    app.state.encode_query = encode_query
    app.state.lock = asyncio.Lock()
    app.state.pool = await asyncpg.create_pool(settings.catalog_dsn, min_size=1,max_size=6)
    # Load before consuming events, so every later change is applied on top.
    app.state.index = await load_index(app.state.pool)
    def encode_book(document):
        return vector_literal(app.state.encoder.text(document))

    async def refresh(book_id):
        await refresh_book(app.state.pool, app.state.index, book_id)

    task = asyncio.create_task(run_jobs(app.state.pool, encode_book, refresh, settings.rabbitmq_url))
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        await app.state.pool.close()

app = FastAPI(lifespan=lifespan)

app.include_router(router)
