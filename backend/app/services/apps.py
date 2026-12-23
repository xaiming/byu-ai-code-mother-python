from fastapi import HTTPException
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Application
from app.schemas import AdminAppFilter, AppFilter, AppSummary, Page

FEATURED_PRIORITY = 99


def owned_apps(user_id: int):
    return select(Application).where(
        Application.user_id == user_id, Application.deleted_at.is_(None)
    )


def admin_apps(filters: AdminAppFilter):
    query = select(Application).where(
        Application.deleted_at.is_not(None)
        if filters.deleted
        else Application.deleted_at.is_(None)
    )
    for column, value in (
        (Application.id, filters.id),
        (Application.user_id, filters.user_id),
        (Application.priority, filters.priority),
    ):
        if value is not None:
            query = query.where(column == value)
    for column, value in (
        (Application.init_prompt, filters.init_prompt),
        (Application.cover, filters.cover),
    ):
        if value.strip():
            query = query.where(column.contains(value.strip(), autoescape=True))
    return query


async def app_page[T: AppSummary](
    session: AsyncSession, query: Select, filters: AppFilter, view: type[T]
) -> Page[T]:
    if filters.q.strip():
        query = query.where(
            Application.app_name.contains(filters.q.strip(), autoescape=True)
        )
    if filters.code_gen_type:
        query = query.where(Application.code_gen_type == filters.code_gen_type)
    column = {
        "id": Application.id,
        "updatedAt": Application.updated_at,
        "priority": Application.priority,
        "appName": Application.app_name,
    }[filters.sort]
    sort = column.asc() if filters.order == "asc" else column.desc()
    total = await session.scalar(query.with_only_columns(func.count(Application.id)))
    rows = await session.scalars(
        query.order_by(sort, Application.id.desc())
        .offset((filters.page - 1) * filters.size)
        .limit(filters.size)
    )
    return Page[view](items=[view.model_validate(row) for row in rows], total=total)


async def find_managed(
    session: AsyncSession, app_id: int, *, lock=False
) -> Application:
    query = select(Application).where(
        Application.id == app_id, Application.deleted_at.is_(None)
    )
    app = await session.scalar(query.with_for_update() if lock else query)
    if not app:
        raise HTTPException(404, "应用不存在")
    return app


async def find_owned(
    session: AsyncSession, user_id: int, app_id: int, *, lock=False
) -> Application:
    query = owned_apps(user_id).where(Application.id == app_id)
    if lock:
        query = query.with_for_update()
    app = await session.scalar(query)
    if not app:
        raise HTTPException(404, "应用不存在")
    return app
