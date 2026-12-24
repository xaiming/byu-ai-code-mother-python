import io
import logging
import zipfile
from contextlib import aclosing
from typing import Annotated
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from sqlalchemy import func, select
from sse_starlette import EventSourceResponse, JSONServerSentEvent
from starlette.concurrency import run_in_threadpool

from app.ai.code_parser import InvalidProject, validate_project
from app.ai.memory import Conversation
from app.api.workflow_runs import subscribe
from app.core.auth import CurrentUser, Session
from app.core.responses import Result
from app.models import Generation, WorkflowRun
from app.schemas import (
    FileEdit,
    GenerateInput,
    Page,
    ProjectView,
    RunCreate,
    VersionView,
)
from app.services import vue_builder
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


@router.put("/file")
async def edit_file(
    app_id: int,
    body: FileEdit,
    request: Request,
    user: CurrentUser,
    session: Session,
) -> Result[VersionView]:
    state = request.app.state
    settings = state.settings
    await find_owned(session, user.id, app_id)
    uid, token_version = user.id, user.token_version
    await session.close()
    conversation = Conversation(uid, app_id)
    lock_timeout = max(
        settings.workflow_timeout_seconds,
        settings.vue_install_timeout + settings.vue_build_timeout + 60,
    )
    async with conversation.exclusive(state.redis, lock_timeout):
        async with state.sessions() as db:
            app = await find_owned(db, uid, app_id)
            row = await latest(db, app)
            if row is None:
                raise HTTPException(409, "应用还没有可编辑的代码版本")
            if row.id != body.base_version:
                raise HTTPException(409, "应用已有更新，请重新加载后再编辑")
            active = await db.scalar(
                select(WorkflowRun.id).where(WorkflowRun.active_app_id == app.id)
            )
            if active:
                raise HTTPException(409, "该应用有未结束任务，请等待任务结束后再编辑")
            files = await sources(settings, app, row)
            previous_turn = await conversation.latest_id(db)
        if body.path not in files:
            raise HTTPException(404, "文件不存在")
        candidate = {**files, body.path: body.content}
        try:
            validate_project(app.code_gen_type, candidate)
        except InvalidProject as exc:
            raise HTTPException(422, str(exc)) from None
        dist = None
        if app.code_gen_type == "vue_project":
            dist, _ = await vue_builder.build_vue(
                settings, candidate, lambda event: None
            )
        generator = Generator(
            app, token_version, state.sessions, state.redis, settings, None
        )
        version = await generator.save(
            f"手动编辑 {body.path}",
            candidate,
            body.base_version,
            previous_turn,
            None,
            f"已手动编辑 {body.path}。",
            dist=dist,
            model="manual",
        )
        assert version is not None
        return Result(data=version)


@router.get("/download")
async def download(
    app_id: int,
    request: Request,
    user: CurrentUser,
    session: Session,
    version: Annotated[int | None, Query(gt=0)] = None,
) -> Response:
    app = await find_owned(session, user.id, app_id)
    row = await latest(session, app, version)
    if row is None:
        raise HTTPException(404, "还没有可下载的代码版本")
    settings = request.app.state.settings
    try:
        files = await run_in_threadpool(read_version, settings.workspace_root, app, row)
    except (OSError, ValueError):
        raise HTTPException(409, "版本文件缺失或已被修改，无法下载") from None
    dist: dict[str, str] = {}
    if row.code_gen_type == "vue_project" and row.dist_manifest is not None:
        try:
            dist = await run_in_threadpool(
                read_version, settings.workspace_root, app, row, dist=True
            )
        except (OSError, ValueError):
            logger.warning("Build output unavailable for download %s", row.id)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            archive.writestr(name, files[name])
        for name in sorted(dist):
            archive.writestr("dist/" + name, dist[name])
    filename = f"{app.app_name}-v{row.id}.zip"
    disposition = (
        f'attachment; filename="app-{app.id}-v{row.id}.zip"; '
        f"filename*=UTF-8''{quote(filename, safe='')}"
    )
    return Response(
        content=buffer.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": disposition, "Cache-Control": "no-store"},
    )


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
