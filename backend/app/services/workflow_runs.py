from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.ai.memory import Conversation
from app.models import User, utc_now
from app.models import WorkflowRun as Run
from app.schemas import RunCreate
from app.services.apps import find_owned
from app.services.generation import latest

TERMINAL = {"COMPLETED", "CANCELLED", "FAILED"}


def owned(uid, aid):
    return select(Run).where(Run.user_id == uid, Run.app_id == aid)


async def get_run(db, uid, aid, rid, lock=False):
    query = owned(uid, aid).where(Run.run_id == rid)
    row = await db.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise HTTPException(404, "工作流任务不存在")
    return row


async def verify_base(db, app, row):
    user = await db.get(User, row.user_id, populate_existing=True)
    if not user or not user.is_active or row.token_version != user.token_version:
        raise HTTPException(403, "账号已停用或登录已失效")
    version = await latest(db, app)
    turn = await Conversation(row.user_id, row.app_id).latest_id(db)
    if (
        version.id if version else None
    ) != row.base_version_id or turn != row.base_turn_id:
        raise HTTPException(409, "对话或代码版本已变化，请基于最新版本重新发送")
    return version


def new_run(app, token_version, request_id, message, settings):
    uid, aid = app.user_id, app.id
    rid = uuid4().hex
    return Run(
        user_id=uid,
        app_id=aid,
        active_app_id=aid,
        run_id=rid,
        thread_id=f"user_{uid}_app_{aid}_task_{rid}",
        request_id=request_id,
        user_message=message,
        token_version=token_version,
        generation_type=app.code_gen_type,
        remaining_ms=1000 * settings.workflow_timeout_seconds,
    )


async def create(state, uid, aid, token_version, body: RunCreate):
    async with state.sessions() as db:
        app = await find_owned(db, uid, aid, lock=True)
        message = body.message or app.init_prompt
        existing = await db.scalar(
            owned(uid, aid).where(Run.request_id == body.request_id)
        )
        if existing:
            if existing.user_message != message or (
                "base_version" in body.model_fields_set
                and existing.base_version_id != body.base_version
            ):
                raise HTTPException(409, "该请求编号已用于其他消息")
            return existing
        if state.codegen_model is None or state.chat_model is None:
            raise HTTPException(503, "后端尚未配置 DEEPSEEK_API_KEY")
        if not state.pool or state.pool.graph is None:
            raise HTTPException(503, "工作流服务未开启")
        if await db.scalar(select(Run.id).where(Run.active_app_id == aid)):
            raise HTTPException(409, "该应用已有未结束任务，请查看进度")
        version = await latest(db, app)
        previous = version.id if version else None
        if "base_version" in body.model_fields_set and previous != body.base_version:
            raise HTTPException(409, "代码已更新，请刷新后重试")
        row = new_run(app, token_version, body.request_id, message, state.settings)
        row.base_version_id = previous
        row.base_turn_id = await Conversation(uid, aid).latest_id(db)
        db.add(row)
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            existing = await db.scalar(
                owned(uid, aid).where(Run.request_id == body.request_id)
            )
            if (
                existing
                and existing.user_message == message
                and existing.base_version_id == previous
            ):
                return existing
            raise HTTPException(409, "应用已有任务") from None
    state.pool.wake.set()
    return row


def finish(row, status, error=None):
    row.status = status
    row.active_app_id = None
    row.lease_until = None
    row.error_message = error
    row.finished_at = utc_now()


async def control(state, db, uid, aid, rid, action):
    app = await find_owned(db, uid, aid, lock=True)
    row = await get_run(db, uid, aid, rid, lock=True)
    if row.status in {"COMPLETED", "CANCELLED"}:
        return row
    if action == "cancel":
        finish(row, "CANCELLED")
        row.retryable = False
    elif action == "pause":
        if row.status in {"PENDING", "RECOVERING"}:
            row.status = "PAUSED"
            row.lease_until = None
        elif row.status == "RUNNING":
            row.status = "PAUSING"
        elif row.status not in {"PAUSED", "PAUSING"}:
            raise HTTPException(409, "任务无法暂停")
    else:
        if row.status in {"RUNNING", "RECOVERING", "PENDING"}:
            return row
        if not (
            (action == "resume" and row.status == "PAUSED")
            or (action == "retry" and row.status == "FAILED" and row.retryable)
        ):
            raise HTTPException(409, "该任务无法继续，请重新提交")
        if not state.pool or state.pool.graph is None:
            raise HTTPException(503, "工作流服务未启动")
        await verify_base(db, app, row)
        row.status = "RECOVERING"
        row.active_app_id = aid
        row.finished_at = row.error_message = None
        row.retryable = False
    try:
        await db.commit()
    except IntegrityError:
        raise HTTPException(409, "应用已有其他任务") from None
    if state.pool:
        state.pool.wake.set()
    return row
