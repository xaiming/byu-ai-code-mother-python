from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Application


def owned_apps(user_id: int):
    return select(Application).where(
        Application.user_id == user_id, Application.deleted_at.is_(None)
    )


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
