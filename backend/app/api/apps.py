import logging
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import func, select
from starlette.concurrency import run_in_threadpool

from app.core.auth import CurrentUser, Session
from app.core.responses import Result
from app.models import Application, utc_now
from app.schemas import AppCreate, AppRename, AppView, Page
from app.services.workspaces import archive_directory, create_directory

router = APIRouter(prefix="/apps", tags=["我的应用"])
logger = logging.getLogger(__name__)


def owned_apps(user_id: int):
    return select(Application).where(
        Application.user_id == user_id, Application.deleted_at.is_(None)
    )


async def find_owned(
    session: Session, user_id: int, app_id: int, *, lock=False
) -> Application:
    query = owned_apps(user_id).where(Application.id == app_id)
    if lock:
        query = query.with_for_update()
    app = await session.scalar(query)
    if not app:
        raise HTTPException(404, "应用不存在")
    return app


@router.post("", status_code=201)
async def create_app(
    body: AppCreate, request: Request, user: CurrentUser, session: Session
) -> Result[AppView]:
    app = Application(
        user_id=user.id,
        app_name=body.app_name or body.init_prompt[:12],
        init_prompt=body.init_prompt,
        code_gen_type=body.code_gen_type,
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
