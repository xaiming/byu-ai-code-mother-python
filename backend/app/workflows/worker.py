"""SQL leases own execution. Redis checkpoints are independent of SSE readers."""

import asyncio
import json
import logging
from contextlib import aclosing
from datetime import timedelta
from time import monotonic

from fastapi import HTTPException
from langgraph.checkpoint.redis.aio import AsyncRedisSaver
from openai import APIConnectionError, RateLimitError
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import or_, select, update
from starlette.concurrency import run_in_threadpool

from app.ai.code_parser import validate_project
from app.ai.memory import Conversation
from app.models import User, utc_now
from app.models import WorkflowRun as Run
from app.services import workflow_drafts
from app.services.apps import find_owned
from app.services.generation import Generator, sources
from app.services.workflow_runs import finish, verify_base
from app.workflows.graph import compile_workflow
from app.workflows.state import Services, WorkflowRequest, initial_state

logger = logging.getLogger(__name__)
LEASE = 30


def stream_key(row):
    return "byu:events:" + row.thread_id


def runnable():
    return (
        Run.status.in_(["PENDING", "RECOVERING", "RUNNING", "PAUSING"]),
        or_(Run.lease_until.is_(None), Run.lease_until <= utc_now()),
    )


async def claim(sessions, run_id=None):
    async with sessions.begin() as db:
        query = select(Run).where(*runnable())
        if run_id:
            query = query.where(Run.run_id == run_id)
        row = await db.scalar(
            query.order_by(Run.id).limit(1).with_for_update(skip_locked=True)
        )
        if row is None:
            return None
        if row.status == "PAUSING":
            row.status = "PAUSED"
            row.lease_until = None
            return None
        result = await db.execute(
            update(Run)
            .where(Run.id == row.id, Run.epoch == row.epoch, *runnable())
            .values(
                epoch=row.epoch + 1,
                started_at=row.started_at or utc_now(),
                status="RUNNING",
                lease_until=utc_now() + timedelta(seconds=LEASE),
            )
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            return None
        await db.refresh(row)
        return row


class LostLease(Exception):
    pass


class Execution:
    def __init__(self, pool, task):
        self.pool = pool
        self.state = pool.state
        self.task = task
        # Stream callbacks, graph nodes and heartbeats can run concurrently.
        self.writes = asyncio.Lock()
        self.started = monotonic()
        self.ref = task.draft_ref
        self.root = self.state.settings.workspace_root

    async def guard(self, db, **changes):
        task = self.task
        app = await find_owned(db, task.user_id, task.app_id, lock=True)
        row = await db.get(Run, task.id, with_for_update=True)
        if (
            row.epoch != task.epoch
            or row.status not in {"RUNNING", "PAUSING"}
            or not row.lease_until
            or row.lease_until <= utc_now()
        ):
            raise LostLease
        user = await db.get(User, task.user_id)
        if not user.is_active or user.token_version != task.token_version:
            raise HTTPException(403, "账号已停用或登录已失效")
        row.remaining_ms = max(
            0, task.remaining_ms - int((monotonic() - self.started) * 1000)
        )
        row.lease_until = utc_now() + timedelta(seconds=LEASE)
        for key, value in changes.items():
            setattr(row, key, value)
        return app, row

    async def record(self, **changes):
        async with self.writes, self.state.sessions.begin() as db:
            _, row = await self.guard(db, **changes)
            return row.status

    async def heartbeat(self):
        while True:
            await asyncio.sleep(1)
            await self.record()

    async def reserve(self):
        async with self.writes, self.state.sessions.begin() as db:
            _, row = await self.guard(db)
            row.model_calls += 1

    async def save_draft(self, files):
        async with self.writes, self.state.sessions.begin() as db:
            app, row = await self.guard(db)
            ref = await run_in_threadpool(
                workflow_drafts.store, self.root, app, row.run_id, files
            )
            row.draft_ref = ref
        self.ref = ref
        return ref

    async def store_dist(self, dist):
        async with self.writes, self.state.sessions.begin() as db:
            app, row = await self.guard(db)
            return await run_in_threadpool(
                workflow_drafts.store, self.root, app, row.run_id, dist, dist=True
            )

    async def load(self, ref):
        # After a crash the last successful Vue tool write may be newer than
        # the last completed node. A draft belongs to this run only.
        return await self.read_snapshot(self.ref or ref)

    async def read_snapshot(self, current):
        if not current:
            return self.original.copy()
        return await run_in_threadpool(
            workflow_drafts.load, self.root, self.app, self.task.run_id, current
        )

    async def emit(self, event):
        if event["event"] == "build_completed" and isinstance(
            event.get("result"), dict
        ):
            await self.record(build_result=event["result"])
        if event["event"] == "node_started":
            await self.record(
                current_step=event["node"], retry_count=event["retry_count"]
            )
        key = stream_key(self.task)
        async with self.pool.redis.pipeline() as pipe:
            pipe.xadd(
                key, {"data": json.dumps(event, ensure_ascii=False)}, maxlen=24000
            )
            pipe.expire(key, 86400)
            await pipe.execute()

    async def run(self):
        task = self.task
        settings = self.state.settings
        async with self.state.sessions() as db:
            app = await find_owned(db, task.user_id, task.app_id)
            version = await verify_base(db, app, task)
            turns = await Conversation(task.user_id, task.app_id).recent(
                db, settings.chat_memory_turns
            )
        self.app = app
        self.original = await sources(settings, app, version)
        services = Services(
            settings,
            self.state.chat_model,
            self.state.codegen_model,
            calls=task.model_calls,
            reserve=self.reserve,
            snapshot=self.save_draft,
            store_dist=self.store_dist,
            load=self.load,
        )
        config = {"configurable": {"thread_id": task.thread_id}}
        graph = self.pool.graph
        snap = await graph.aget_state(config)
        start = None
        if not snap.values:
            if task.checkpoint_id:
                raise HTTPException(409, "工作流检查点缺失，无法安全恢复")
            start = initial_state(
                WorkflowRequest(
                    originalPrompt=task.user_message, codeGenType=task.generation_type
                ),
                task.user_id,
            )
            start.update(
                app_id=app.id,
                app_name=app.app_name,
                init_prompt=app.init_prompt,
                base_version=task.base_version_id,
                thread_id=task.thread_id,
                run_id=task.run_id,
                history=[t.model_dump(mode="json") for t in turns],
            )
        await self.emit(
            {
                "event": "workflow_started",
                "run_id": task.run_id,
                "max_retries": settings.workflow_max_retries,
                "recovered": task.epoch > 1,
            }
        )
        retried = False
        while True:
            if start is None:
                values = snap.values
                if (
                    values.get("run_id"),
                    values.get("user_id"),
                    values.get("app_id"),
                ) != (task.run_id, task.user_id, task.app_id):
                    raise HTTPException(409, "检查点与应用不匹配")
                quality = values.get("quality_result")
                services.resume_base = None
                if (
                    "code_generator" in snap.next
                    and self.ref
                    and self.ref != values.get("draft_ref")
                ):
                    services.resume_base = await self.read_snapshot(
                        values.get("draft_ref")
                    )
                async with self.writes, self.state.sessions.begin() as db:
                    _, row = await self.guard(
                        db,
                        checkpoint_id=snap.config["configurable"]["checkpoint_id"],
                        current_step=values["current_step"],
                        intent=values.get("intent"),
                        quality_result=quality,
                        build_result=values.get("build_result"),
                        retry_count=values["retry_count"],
                    )
                    if row.status == "PAUSING":
                        row.status = "PAUSED"
                        row.lease_until = None
                        return
                if not snap.next:
                    break
            # Stop between nodes so PAUSE uses a committed checkpoint.
            try:
                async with aclosing(
                    graph.astream(
                        start,
                        config=config,
                        context=services,
                        stream_mode="custom",
                        interrupt_after="*",
                        durability="sync",
                        version="v2",
                    )
                ) as stream:
                    async for part in stream:
                        if part["type"] == "custom":
                            await self.emit(part["data"])
            except HTTPException as exc:
                transient = (
                    exc.status_code == 504 and isinstance(exc.__cause__, TimeoutError)
                ) or isinstance(exc.__cause__, (APIConnectionError, RateLimitError))
                if (
                    retried
                    or not transient
                    or services.calls >= settings.workflow_max_model_calls
                ):
                    raise
                retried = True
                await self.emit({"event": "model_retry"})
                await asyncio.sleep(1)
            snap = await graph.aget_state(config)
            start = None
        if values["status"] != "completed":
            raise HTTPException(422, values["error_message"] or "工作流未完成")
        answer = values.get("answer")
        files = {}
        dist = None
        if answer is None:
            if not values.get("draft_ref") or values["draft_ref"] != self.ref:
                raise HTTPException(409, "最终草稿与检查点不一致")
            files = await self.load(values["draft_ref"])
            validate_project(task.generation_type, files)
            if task.generation_type == "vue_project":
                ref = values.get("build_result_dir")
                if not ref or values.get("build_status") != "built":
                    raise HTTPException(409, "缺少已验证的 Vue 构建产物，请重新提交")
                try:
                    dist = await run_in_threadpool(
                        workflow_drafts.load,
                        self.root,
                        app,
                        task.run_id,
                        ref,
                        dist=True,
                    )
                except (OSError, ValueError):
                    raise HTTPException(
                        409, "Vue 构建产物缺失或已被修改，请重新提交"
                    ) from None
        generator = Generator(
            app,
            task.token_version,
            self.state.sessions,
            self.state.redis,
            settings,
            self.state.codegen_model,
        )
        await generator.save(
            task.user_message,
            files,
            task.base_version_id,
            task.base_turn_id,
            answer,
            values.get("summary", ""),
            task=task,
            dist=dist,
        )

    async def execute(self):
        work = asyncio.create_task(self.run())
        beat = asyncio.create_task(self.heartbeat())
        try:
            async with asyncio.timeout(self.task.remaining_ms / 1000):
                done, _ = await asyncio.wait(
                    [work, beat], return_when=asyncio.FIRST_COMPLETED
                )
                for job in done:
                    job.result()
        finally:
            for job in (work, beat):
                job.cancel()
            await asyncio.gather(work, beat, return_exceptions=True)

    async def failed(self, exc):
        async with self.writes, self.state.sessions.begin() as db:
            row = await db.get(Run, self.task.id, with_for_update=True)
            if row.epoch != self.task.epoch or row.status not in {"RUNNING", "PAUSING"}:
                return
            if row.status == "PAUSING":
                row.status = "PAUSED"
                row.lease_until = None
                return
            message = "工作流执行失败，请检查服务状态"
            if isinstance(exc, HTTPException):
                message = str(exc.detail)
            elif isinstance(exc, TimeoutError):
                message = "工作流执行超时"
            elif isinstance(exc, RedisError):
                message = "工作流存储暂不可用"
            row.remaining_ms = max(
                0, self.task.remaining_ms - int((monotonic() - self.started) * 1000)
            )
            row.retryable = (
                row.remaining_ms > 0
                and row.model_calls < self.state.settings.workflow_max_model_calls
                and (
                    not isinstance(exc, HTTPException)
                    or exc.status_code >= 500
                    or exc.status_code == 429
                )
            )
            finish(row, "FAILED", message)


class WorkerPool:
    def __init__(self, state):
        self.state = state
        self.redis = Redis.from_url(
            str(state.settings.workflow_redis_url),
            socket_connect_timeout=3,
            socket_timeout=8,
        )
        self.wake = asyncio.Event()
        self.jobs = []
        self.graph = None

    async def setup(self):
        self.saver = AsyncRedisSaver(
            redis_client=self.redis, ttl={"default_ttl": 10080, "refresh_on_read": True}
        )
        await self.saver.asetup()
        self.graph = compile_workflow(self.saver)

    async def start(self):
        try:
            await self.setup()
        except Exception as exc:
            if not self.state.settings.workflow_workers:
                raise
            logger.warning("Workflow store unavailable (%s)", type(exc).__name__)
            self.jobs = [asyncio.create_task(self.reconnect())]
            return
        self.start_workers()

    async def reconnect(self):
        while self.graph is None:
            await asyncio.sleep(5)
            try:
                await self.setup()
            except Exception as exc:
                logger.warning("Workflow setup failed (%s)", type(exc).__name__)
        self.start_workers()

    def start_workers(self):
        self.jobs = [
            asyncio.create_task(self.loop())
            for _ in range(self.state.settings.workflow_workers)
        ]

    async def stop(self):
        for j in self.jobs:
            j.cancel()
        await asyncio.gather(*self.jobs, return_exceptions=True)
        await self.redis.aclose()

    async def loop(self):
        while True:
            try:
                task = await claim(self.state.sessions)
                if task is None:
                    try:
                        await asyncio.wait_for(self.wake.wait(), 2)
                    except TimeoutError:
                        pass
                    self.wake.clear()
                    continue
                execution = Execution(self, task)
                try:
                    await execution.execute()
                except LostLease:
                    pass
                except Exception as exc:
                    logger.warning(
                        "Run %s failed (%s)", task.run_id, type(exc).__name__
                    )
                    await execution.failed(exc)
            except Exception as exc:
                logger.warning("Worker not ready (%s)", type(exc).__name__)
                await asyncio.sleep(3)
