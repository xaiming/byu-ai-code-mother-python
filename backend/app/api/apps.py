import logging
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from app.ai.routing import route_mode
from app.core.auth import Admin, CurrentUser, Session, unauthorized
from app.core.responses import Result
from app.models import Application, User, utc_now
from app.schemas import (
    AdminAppFilter,
    AdminAppUpdate,
    AdminAppView,
    AppCreate,
    AppFilter,
    AppRename,
    AppSummary,
    AppView,
    Page,
)
from app.services.apps import (
    FEATURED_PRIORITY,
    admin_apps,
    app_page,
    find_managed,
    find_owned,
    owned_apps,
)
from app.services.workspaces import archive_directory, create_directory

router = APIRouter(prefix="/apps", tags=["我的应用"])
admin_router = APIRouter(prefix="/admin/apps", tags=["应用管理"])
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
    filters: Annotated[AppFilter, Query()],
) -> Result[Page[AppView]]:
    return Result(data=await app_page(session, owned_apps(user.id), filters, AppView))


@router.get("/featured")
async def featured(
    user: CurrentUser, session: Session, filters: Annotated[AppFilter, Query()]
) -> Result[Page[AppSummary]]:
    query = select(Application).where(
        Application.deleted_at.is_(None), Application.priority == FEATURED_PRIORITY
    )
    return Result(data=await app_page(session, query, filters, AppSummary))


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
    return await archive(app, request, session)


@admin_router.get("")
async def list_managed(
    admin: Admin, session: Session, filters: Annotated[AdminAppFilter, Query()]
) -> Result[Page[AdminAppView]]:
    return Result(
        data=await app_page(session, admin_apps(filters), filters, AdminAppView)
    )


@admin_router.get("/{app_id}")
async def managed_detail(
    app_id: int, admin: Admin, session: Session
) -> Result[AdminAppView]:
    return Result(data=AdminAppView.model_validate(await find_managed(session, app_id)))


@admin_router.patch("/{app_id}")
async def update_managed(
    app_id: int, body: AdminAppUpdate, admin: Admin, session: Session
) -> Result[AdminAppView]:
    app = await find_managed(session, app_id, lock=True)
    for key, value in body.model_dump(mode="json", exclude_unset=True).items():
        setattr(app, key, value)
    await session.commit()
    return Result(data=AdminAppView.model_validate(app))


@admin_router.delete("/{app_id}")
async def delete_managed(
    app_id: int, request: Request, admin: Admin, session: Session
) -> Result[bool]:
    return await archive(
        await find_managed(session, app_id, lock=True), request, session
    )


async def archive(app: Application, request: Request, session: Session) -> Result[bool]:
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
