import logging
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.ai.models import build_model
from app.api import apps, chat, code, health, users, workflow_runs, workflows
from app.core.config import Settings
from app.core.database import create_engine
from app.core.responses import register_handlers
from app.workflows.worker import WorkerPool

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    state = app.state
    settings = state.settings
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    async with AsyncExitStack() as stack:
        state.engine = create_engine(settings)
        stack.push_async_callback(state.engine.dispose)
        state.sessions = async_sessionmaker(state.engine, expire_on_commit=False)
        state.redis = Redis.from_url(str(settings.redis_url), decode_responses=True)
        stack.push_async_callback(state.redis.aclose)
        state.chat_model = build_model(settings)
        if state.chat_model is not None:
            stack.push_async_callback(state.chat_model.root_async_client.close)
        state.codegen_model = build_model(settings, codegen=True)
        if state.codegen_model is not None:
            stack.push_async_callback(state.codegen_model.root_async_client.close)
        state.pool = None
        if settings.chat_configured and settings.workflow_workers:
            state.pool = WorkerPool(state)
            stack.push_async_callback(state.pool.stop)
            await state.pool.start()
        logger.info("Application started")
        yield
    logger.info("Connections closed")


def create_app(settings: Settings | None = None) -> FastAPI:
    app = FastAPI(
        title="BYU AI Code Mother",
        version="0.10.0",
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.settings = settings or Settings()
    register_handlers(app)
    for router in (
        health.router,
        users.router,
        apps.router,
        apps.admin_router,
        chat.router,
        code.router,
        workflows.router,
        workflow_runs.router,
    ):
        app.include_router(router, prefix="/api")
    return app


app = create_app()
