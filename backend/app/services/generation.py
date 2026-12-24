import asyncio
from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass

import anyio
from fastapi import HTTPException
from langchain_openai import ChatOpenAI
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.concurrency import run_in_threadpool

from app.ai.code_parser import validate_project
from app.ai.codegen import code_messages
from app.ai.draft import Draft
from app.ai.memory import Conversation
from app.core.auth import unauthorized
from app.core.config import Settings
from app.models import Application, ChatTurn, Generation, User, WorkflowRun, utc_now
from app.schemas import GenerateInput, VersionView
from app.services import vue_builder
from app.services.apps import find_owned
from app.services.code_files import manifest, read_version, write_version


def versions(app: Application):
    return (
        select(Generation)
        .where(
            Generation.user_id == app.user_id,
            Generation.app_id == app.id,
        )
        .order_by(Generation.id.desc())
    )


async def latest(
    db: AsyncSession, app: Application, version: int | None = None
) -> Generation | None:
    query = versions(app)
    if version is not None:
        query = query.where(Generation.id == version)
    row = await db.scalar(query.limit(1))
    if not row and version is not None:
        raise HTTPException(404, "代码版本不存在")
    return row


async def sources(
    settings: Settings, app: Application, row: Generation | None
) -> dict[str, str]:
    if row is None:
        return {}
    try:
        return await run_in_threadpool(read_version, settings.workspace_root, app, row)
    except (OSError, ValueError) as exc:
        raise HTTPException(409, "版本文件缺失或已被修改，无法读取") from exc


@dataclass
class Generator:
    app: Application
    token_version: int
    sessions: async_sessionmaker[AsyncSession]
    redis: Redis
    settings: Settings
    model: ChatOpenAI

    async def save(
        self,
        instruction: str,
        files: dict[str, str],
        previous: int | None,
        previous_turn: int | None,
        answer: str | None,
        summary: str,
        task: WorkflowRun | None = None,
        dist: dict[str, str] | None = None,
        model: str | None = None,
    ) -> VersionView | None:
        async with self.sessions.begin() as db:
            app = await find_owned(db, self.app.user_id, self.app.id, lock=True)
            run = await db.scalar(
                select(WorkflowRun)
                .where(WorkflowRun.active_app_id == app.id)
                .with_for_update()
            )
            if task:
                if (
                    not run
                    or run.id != task.id
                    or run.epoch != task.epoch
                    or run.status != "RUNNING"
                    or not run.lease_until
                    or run.lease_until <= utc_now()
                ):
                    raise HTTPException(409, "任务已停止或被其他执行器接管")
            elif run:
                raise HTTPException(409, "工作流正在执行")
            user = await db.get(User, app.user_id, with_for_update=True)
            if (
                not user
                or not user.is_active
                or user.token_version != self.token_version
            ):
                raise unauthorized()
            current = await latest(db, app)
            if (current.id if current else None) != previous:
                raise HTTPException(409, "应用已有更新，请重新加载")
            if await Conversation(app.user_id, app.id).latest_id(db) != previous_turn:
                raise HTTPException(409, "对话已更新，请重新加载")
            model_name = model or self.settings.deepseek_model
            turn = ChatTurn(
                user_id=app.user_id,
                app_id=app.id,
                model=model_name,
                question=instruction,
                answer=answer or "",
            )
            db.add(turn)
            if run:
                await db.flush()
                run.result_turn_id = turn.id
                run.status = "COMPLETED"
                run.active_app_id = run.lease_until = None
                run.finished_at = utc_now()
            if answer is not None:
                return None
            if app.code_gen_type == "vue_project" and not dist:
                raise HTTPException(409, "Vue 工程尚未构建，无法保存版本")
            row = Generation(
                app_id=app.id,
                user_id=app.user_id,
                model=model_name,
                code_gen_type=app.code_gen_type,
                instruction=instruction,
                manifest=manifest(files),
                dist_manifest=manifest(dist) if dist else None,
            )
            db.add(row)
            await db.flush()
            if run:
                run.result_version_id = row.id
            action = "更新" if previous else "生成"
            description = summary or f"已{action}网站，共 {len(files)} 个文件。"
            turn.answer = f"{description} 已保存版本 #{row.id}。"
            await db.flush()
            await run_in_threadpool(
                write_version, self.settings.workspace_root, app, row, files, dist
            )
            result = VersionView.model_validate(row)
        return result

    async def run(self, body: GenerateInput) -> AsyncIterator[dict]:
        app = self.app
        mode = app.code_gen_type
        timeout = self.settings.codegen_timeout_seconds
        conversation = Conversation(app.user_id, app.id)
        async with conversation.exclusive(self.redis, timeout):
            async with self.sessions() as db:
                row = await latest(db, app)
                history = await conversation.load(
                    db, self.redis, self.settings.chat_memory_turns
                )
            previous = row.id if row else None
            if (
                "base_version" in body.model_fields_set
                and body.base_version != previous
            ):
                raise HTTPException(409, "代码已更新，请刷新后重试")
            original = await sources(self.settings, app, row)
            instruction = body.message or app.init_prompt
            context = code_messages(
                mode, app.init_prompt, instruction, original, history
            )
            yield {"event": "start", "mode": mode, "baseVersion": previous}
            draft = Draft(mode, original)
            async with aclosing(draft.run(self.model, context, timeout)) as output:
                async for event in output:
                    yield event
            answer = draft.answer
            dist = None
            if answer is None:
                validate_project(mode, draft.files)
                if mode == "vue_project":
                    queue: asyncio.Queue[dict | None] = asyncio.Queue()
                    build = asyncio.create_task(
                        vue_builder.build_vue(
                            self.settings, draft.files, queue.put_nowait
                        )
                    )
                    build.add_done_callback(lambda _: queue.put_nowait(None))
                    try:
                        while True:
                            event = await queue.get()
                            if event is None:
                                break
                            yield event
                        dist, _ = await build
                    finally:
                        if not build.done():
                            build.cancel()
                            await asyncio.gather(build, return_exceptions=True)
            # Once the full project is validated, finish publication on disconnect.
            with anyio.CancelScope(shield=True):
                version = await self.save(
                    instruction,
                    draft.files,
                    previous,
                    history[-1].id if history else None,
                    answer,
                    draft.summary,
                    dist=dist,
                )
        if version is None:
            yield {"event": "done", "version": None, "answer": answer}
            return
        yield {
            "event": "done",
            "version": version.model_dump(mode="json", by_alias=True),
        }
