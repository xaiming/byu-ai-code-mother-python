from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass

from fastapi import HTTPException
from langchain_openai import ChatOpenAI
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.memory import Conversation
from app.ai.models import generate, messages
from app.core.auth import unauthorized
from app.core.config import Settings
from app.models import ChatTurn, User, WorkflowRun
from app.schemas import TurnView
from app.services.apps import find_owned


@dataclass
class Chat:
    conversation: Conversation
    token_version: int
    prompt: str
    settings: Settings
    sessions: async_sessionmaker[AsyncSession]
    redis: Redis
    model: ChatOpenAI

    async def save(self, question: str, answer: str, previous: int | None) -> TurnView:
        uid, aid = self.conversation.user_id, self.conversation.app_id
        async with self.sessions.begin() as db:
            # Recheck after the model call, including changes from another worker.
            await find_owned(db, uid, aid, lock=True)
            if await db.scalar(
                select(WorkflowRun.id).where(WorkflowRun.active_app_id == aid)
            ):
                raise HTTPException(409, "工作流正在执行")
            owner = await db.get(User, uid)
            if (
                not owner
                or not owner.is_active
                or owner.token_version != self.token_version
            ):
                raise unauthorized()
            if await self.conversation.latest_id(db) != previous:
                raise HTTPException(409, "对话已更新，请刷新后重试")
            row = ChatTurn(
                user_id=uid,
                app_id=aid,
                question=question,
                answer=answer,
                model=self.settings.deepseek_model,
            )
            db.add(row)
            await db.flush()
            result = TurnView.model_validate(row)
        return result

    async def run(
        self, question: str, *, stream: bool
    ) -> AsyncIterator[str | TurnView]:
        limit = self.settings.chat_memory_turns
        timeout = self.settings.chat_timeout_seconds
        async with self.conversation.exclusive(self.redis, timeout):
            async with self.sessions() as db:
                history = await self.conversation.load(db, self.redis, limit)
            context = messages(self.prompt, history, question)
            parts = []
            async with aclosing(
                generate(self.model, context, stream, timeout)
            ) as chunks:
                async for text in chunks:
                    parts.append(text)
                    if stream:
                        yield text
            answer = "".join(parts)
            if not answer.strip():
                raise HTTPException(502, "模型返回空回复，请重试")
            turn = await self.save(
                question, answer, history[-1].id if history else None
            )
            await self.conversation.store(
                self.redis, [*history, turn][-limit:], self.settings.chat_memory_ttl
            )
        yield turn
