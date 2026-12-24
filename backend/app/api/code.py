import logging
from contextlib import aclosing
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from sqlalchemy import func
from sse_starlette import EventSourceResponse, JSONServerSentEvent
from starlette.concurrency import run_in_threadpool

from app.ai.code_parser import InvalidProject
from app.api.workflow_runs import subscribe
from app.core.auth import CurrentUser, Session
from app.core.responses import Result
from app.models import Generation
from app.schemas import GenerateInput, Page, ProjectView, RunCreate, VersionView
from app.services.apps import find_owned
from app.services.code_files import read_version
from app.services.generation import Generator, latest, sources, versions
from app.services.workflow_runs import create

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/apps/{app_id}/code", tags=["应用代码"])


@router.get("")
async def project(
    app_id: int,
    request: Request,
    response: Response,
    user: CurrentUser,
    session: Session,
    version: Annotated[int | None, Query(gt=0)] = None,
) -> Result[ProjectView]:
    app = await find_owned(session, user.id, app_id)
    row = await latest(session, app, version)
    state = request.app.state
    response.headers["Cache-Control"] = "no-store"
    dist = error = None
    if row and row.dist_manifest is not None:
        try:
            dist = await run_in_threadpool(
                read_version, state.settings.workspace_root, app, row, dist=True
            )
        except (OSError, ValueError):
            error = "构建产物缺失或已被修改，无法预览。可查看源码或切换版本。"
    return Result(
        data=ProjectView(
            dist=dist,
            build_error=error,
            version=VersionView.model_validate(row) if row else None,
            files=await sources(state.settings, app, row),
            configured=state.codegen_model is not None,
        )
    )


@router.get("/versions")
async def history(
    app_id: int,
    response: Response,
    user: CurrentUser,
    session: Session,
    page: Annotated[int, Query(ge=1, le=1000000)] = 1,
    size: Annotated[int, Query(ge=1, le=50)] = 20,
) -> Result[Page[VersionView]]:
    app = await find_owned(session, user.id, app_id)
    query = versions(app)
    total = await session.scalar(
        query.order_by(None).with_only_columns(func.count(Generation.id))
    )
    rows = await session.scalars(query.offset((page - 1) * size).limit(size))
    response.headers["Cache-Control"] = "no-store"
    return Result(data=Page[VersionView](items=list(rows), total=total))


@router.post(
    "/generate",
    response_class=EventSourceResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def generate_code(
    app_id: int,
    body: GenerateInput,
    request: Request,
    user: CurrentUser,
    session: Session,
    idempotency_key: Annotated[
        str | None, Header(pattern="^[A-Za-z0-9_-]{1,64}$")
    ] = None,
) -> EventSourceResponse:
    app = await find_owned(session, user.id, app_id)
    state = request.app.state
    if state.codegen_model is None:
        raise HTTPException(503, "后端尚未配置 DEEPSEEK_API_KEY")
    if state.pool is not None:
        uid, version = user.id, user.token_version
        await session.close()
        payload = RunCreate(
            requestId=idempotency_key or uuid4().hex,
            **body.model_dump(by_alias=True, exclude_unset=True),
        )
        row = await create(state, uid, app_id, version, payload)
        return subscribe(state, row, version, legacy=True)
    generator = Generator(
        app,
        user.token_version,
        state.sessions,
        state.redis,
        state.settings,
        state.codegen_model,
    )
    await session.close()

    async def events():
        try:
            async with aclosing(generator.run(body)) as stream:
                async for item in stream:
                    yield JSONServerSentEvent(event=item.pop("event"), data=item)
        except InvalidProject as exc:
            yield JSONServerSentEvent(
                event="error", data={"code": 50200, "message": str(exc)}
            )
        except HTTPException as exc:
            yield JSONServerSentEvent(
                event="error",
                data={"code": exc.status_code * 100, "message": exc.detail},
            )
        except Exception as exc:
            logger.error(
                "Generation failed for app %s (%s)", app_id, type(exc).__name__
            )
            yield JSONServerSentEvent(
                event="error",
                data={"code": 50000, "message": "代码生成或保存失败，请重新加载版本"},
            )

    return EventSourceResponse(
        events(), ping=15, send_timeout=15, headers={"Cache-Control": "no-store"}
    )
