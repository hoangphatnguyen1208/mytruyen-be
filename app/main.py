from fastapi import FastAPI, logger
from app.api.main import api_router
from app.dashboard.router import dashboard_cache
from app.core.config import settings
from starlette.exceptions import HTTPException as StarletteHTTPException
from app.schema.response import Response
from fastapi.responses import JSONResponse
from starlette.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
import logging
from httpx import AsyncClient
from starlette.middleware.gzip import GZipMiddleware
from aio_pika import connect_robust, Message, DeliveryMode

# device = torch.device("cpu")
logger = logging.getLogger("main")
from arq.connections import RedisSettings
from arq import create_pool

@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.redis_pool = await create_pool(RedisSettings(
        host=settings.REDIS_HOST,
        port=settings.REDIS_PORT,
        password=settings.REDIS_PASSWORD
    ))
    logger.info("Redis pool for arq created successfully.")


    app.state.rabbitmq_connection = await connect_robust(url=settings.RABBITMQ_URL)
    app.state.rabbitmq_channel = await app.state.rabbitmq_connection.channel()
    await app.state.rabbitmq_channel.declare_queue(settings.RABBITMQ_QUEUE_CRAWL, durable=True)
    logger.info("RabbitMQ channel created successfully.")
    
    async with AsyncClient(base_url="http://catalog-search:8090", trust_env=False, timeout=20) as rank_client:
        app.state.rank_client = rank_client
        async with (
            dashboard_cache(app.state.redis_pool),
            AsyncClient(base_url=settings.SEARCH_HARNESS_URL, timeout=95, trust_env=False) as harness_client,
            AsyncClient(
                base_url=settings.SOURCE_API_URL.rstrip("/"),
                timeout=settings.SOURCE_API_TIMEOUT_SECONDS,
                follow_redirects=True,
            ) as source_client,
        ):
            app.state.harness_client = harness_client
            app.state.source_client = source_client
            yield

    await app.state.redis_pool.close()
    del app.state.redis_pool
    await app.state.rabbitmq_channel.close()
    del app.state.rabbitmq_channel

app = FastAPI(
    title=settings.PROJECT_NAME,
    lifespan=lifespan
)

class CatalogCompression(GZipMiddleware):
    paths = {settings.API_V1_STR + path for path in ("/books", "/search/title", "/search/embedding", "/search/meili", "/dashboard/public", "/dashboard/view")}

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] == "GET" and scope["path"] in self.paths:
            await super().__call__(scope, receive, send)
        else:
            await self.app(scope, receive, send)


app.add_middleware(CatalogCompression, minimum_size=2048, compresslevel=3)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request, exc):
    return JSONResponse(
        status_code=exc.status_code,
        content=Response(
            status_code=exc.status_code,
            success=False,
            message=str(exc.detail),
            data=None
        ).model_dump()
    )

app.include_router(api_router, prefix=settings.API_V1_STR)
