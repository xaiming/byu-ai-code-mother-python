import logging
from importlib.metadata import version

from fastapi import FastAPI

from byu_ai_code_mother.api.v1 import health
from byu_ai_code_mother.core.config import Settings
from byu_ai_code_mother.core.exceptions import register_exception_handlers
from byu_ai_code_mother.core.logging import configure_logging

logger = logging.getLogger(__name__)


def create_app() -> FastAPI:
    settings = Settings()
    configure_logging(settings.app_debug)
    app = FastAPI(title=settings.app_name, version=version("byu-ai-code-mother"))
    register_exception_handlers(app)
    app.include_router(health.router, prefix="/api/v1")
    logger.info("应用已初始化 %s (%s)", settings.app_name, settings.app_env)
    return app


app = create_app()
