import logging
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import func
from starlette.concurrency import run_in_threadpool

from app.ai.routing import route_mode
from app.core.auth import CurrentUser, Session, unauthorized
from app.core.responses import Result
from app.models import Application, User, utc_now
from app.schemas import AppCreate, AppRename, AppView, Page
from app.services.apps import find_owned, owned_apps
from app.services.workspaces import archive_directory, create_directory

router = APIRouter(prefix="/apps", tags=["我的应用"])
logger = logging.getLogger(__name__)


@router.post("", status_code=201)
async def create_app(
    body: AppCreate, request: Request, user: CurrentUser, session: Session
) -> Result[AppView]:
    mode = body.code_gen_type
    if mode == "auto":
        uid, token_version = user.id, user.token_version
        await session.close()
        mode = await route_mode(request.app.state.chat_model, body.init_prompt)
        user = await session.get(User, uid)
        if not user or not user.is_active or user.token_version != token_version:
            raise unauthorized()
    app = Application(
        user_id=user.id,
        app_name=body.app_name or body.init_prompt[:12],
        init_prompt=body.init_prompt,
        code_gen_type=mode,
    )
    session.add(app)
    await session.flush()
    try:
        directory = await run_in_threadpool(
            create_directory, request.app.state.settings.workspace_root, app
        )
    except OSError as exc:
        logger.warning(
            "Cannot create workspace for app %s: %s", app.id, type(exc).__name__
        )
        raise HTTPException(409, "无法创建应用代码目录") from exc
    try:
        await session.commit()
    except BaseException:
        # Never recursively remove files on a failed database transaction.
        directory.rmdir()
        raise
    return Result(data=AppView.model_validate(app))


@router.get("")
async def list_apps(
    user: CurrentUser,
    session: Session,
    page: Annotated[int, Query(ge=1, le=1000000)] = 1,
    size: Annotated[int, Query(ge=1, le=50)] = 12,
    q: Annotated[str, Query(max_length=128)] = "",
) -> Result[Page[AppView]]:
    query = owned_apps(user.id)
    if q.strip():
        query = query.where(Application.app_name.contains(q.strip(), autoescape=True))
    total = await session.scalar(query.with_only_columns(func.count(Application.id)))
    rows = await session.scalars(
        query.order_by(Application.id.desc()).offset((page - 1) * size).limit(size)
    )
    return Result(data=Page[AppView](items=list(rows), total=total))


@router.get("/{app_id}")
async def detail(app_id: int, user: CurrentUser, session: Session) -> Result[AppView]:
    app = await find_owned(session, user.id, app_id)
    return Result(data=AppView.model_validate(app))


@router.patch("/{app_id}")
async def rename(
    app_id: int, body: AppRename, user: CurrentUser, session: Session
) -> Result[AppView]:
    app = await find_owned(session, user.id, app_id, lock=True)
    app.app_name = body.app_name
    await session.commit()
    return Result(data=AppView.model_validate(app))


@router.delete("/{app_id}")
async def delete_app(
    app_id: int, request: Request, user: CurrentUser, session: Session
) -> Result[bool]:
    app = await find_owned(session, user.id, app_id, lock=True)
    app.deleted_at = utc_now()
    await session.flush()
    try:
        moved = await run_in_threadpool(
            archive_directory, request.app.state.settings.workspace_root, app
        )
    except OSError as exc:
        logger.warning(
            "Cannot archive workspace for app %s: %s", app.id, type(exc).__name__
        )
        raise HTTPException(409, "无法归档应用代码目录") from exc
    try:
        await session.commit()
    except BaseException:
        if moved:
            original, archived = moved
            archived.rename(original)
        raise
    return Result(data=True)
