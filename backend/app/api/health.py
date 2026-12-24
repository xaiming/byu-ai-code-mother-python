import asyncio
import logging
from collections.abc import Awaitable, Callable
from time import perf_counter

from fastapi import APIRouter, Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from app.core.database import ping_database
from app.core.responses import Result

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/health", tags=["服务状态"])


class Check(BaseModel):
    ok: bool
    latency_ms: float


class Dependencies(BaseModel):
    mysql: Check
    redis: Check
    workflow: Check | None = None


async def probe(
    name: str, check: Callable[[], Awaitable[bool]], timeout: float
) -> Check:
    start = perf_counter()
    try:
        async with asyncio.timeout(timeout):
            ok = await check()
    except Exception as exc:
        logger.warning("%s probe failed (%s)", name, type(exc).__name__)
        ok = False
    return Check(ok=ok, latency_ms=round((perf_counter() - start) * 1000, 2))


@router.get("/", response_class=PlainTextResponse)
async def liveness() -> str:
    """进程存活探测，兼容 Java 健康接口。"""
    return "healthy"


@router.get("/ready", responses={503: {"model": Result[Dependencies]}})
async def readiness(request: Request, response: Response) -> Result[Dependencies]:
    """探测 MySQL、会话缓存和已启用的工作流存储。"""
    state = request.app.state
    timeout = state.settings.probe_timeout
    mysql, redis = await asyncio.gather(
        probe("mysql", lambda: ping_database(state.engine), timeout),
        probe("redis", state.redis.ping, timeout),
    )
    response.headers["Cache-Control"] = "no-store"
    workflow = None
    if state.pool:
        workflow = await probe("workflow", state.pool.redis.ping, timeout)
        workflow.ok = workflow.ok and state.pool.graph is not None
    data = Dependencies(mysql=mysql, redis=redis, workflow=workflow)
    if not (mysql.ok and redis.ok and (workflow is None or workflow.ok)):
        response.status_code = 503
        return Result(code=50300, message="依赖服务未就绪", data=data)
    return Result(data=data)
