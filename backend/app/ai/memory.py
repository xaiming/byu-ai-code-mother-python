import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import anyio
from fastapi import HTTPException
from pydantic import TypeAdapter, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ChatTurn
from app.schemas import TurnView

logger = logging.getLogger(__name__)
window = TypeAdapter(list[TurnView])


@dataclass(frozen=True)
class Conversation:
    user_id: int
    app_id: int

    @property
    def key(self) -> str:
        return f"byu:chat:v1:{self.user_id}:{self.app_id}"

    def query(self):
        return (
            select(ChatTurn)
            .where(ChatTurn.user_id == self.user_id, ChatTurn.app_id == self.app_id)
            .order_by(ChatTurn.id.desc())
        )

    async def recent(
        self, db: AsyncSession, limit: int, before: int | None = None
    ) -> list[TurnView]:
        query = self.query()
        if before is not None:
            query = query.where(ChatTurn.id < before)
        rows = (await db.scalars(query.limit(limit))).all()
        return [TurnView.model_validate(row) for row in reversed(rows)]

    async def latest_id(self, db: AsyncSession) -> int | None:
        return await db.scalar(self.query().with_only_columns(ChatTurn.id).limit(1))

    @asynccontextmanager
    async def exclusive(self, redis: Redis, timeout: int) -> AsyncIterator[None]:
        lock = redis.lock(
            self.key + ":lock", timeout=timeout + 30, blocking=False, thread_local=False
        )
        try:
            async with asyncio.timeout(5):
                acquired = await lock.acquire()
        except (RedisError, TimeoutError) as exc:
            raise HTTPException(503, "对话存储暂不可用") from exc
        if not acquired:
            raise HTTPException(409, "该应用正在回复，请等待本轮结束")
        try:
            yield
        finally:
            # A disconnected SSE request is already cancelled. Still release our lease.
            with anyio.move_on_after(3, shield=True):
                try:
                    await lock.release()
                except RedisError as exc:
                    logger.warning("Chat lock release failed (%s)", type(exc).__name__)

    async def load(self, db: AsyncSession, redis: Redis, limit: int) -> list[TurnView]:
        latest = await self.latest_id(db)
        if latest is None:
            return []
        try:
            async with asyncio.timeout(3):
                raw = await redis.get(self.key)
            if raw:
                cached = window.validate_json(raw)
                if cached and cached[-1].id == latest:
                    return cached[-limit:]
        except (ValidationError, RedisError, TimeoutError) as exc:
            logger.warning("Reloading chat window from SQL (%s)", type(exc).__name__)
        return await self.recent(db, limit)

    async def store(self, redis: Redis, turns: list[TurnView], ttl: int) -> None:
        try:
            async with asyncio.timeout(3):
                await redis.set(self.key, window.dump_json(turns), ex=ttl)
        except (RedisError, TimeoutError) as exc:
            # The SQL transaction has committed. The next call checks the latest ID.
            logger.warning("Chat window update failed (%s)", type(exc).__name__)
