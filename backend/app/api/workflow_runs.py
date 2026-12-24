import json
from typing import Annotated, Literal

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from redis.exceptions import RedisError
from sqlalchemy import func
from sse_starlette import EventSourceResponse, JSONServerSentEvent

from app.core.auth import CurrentUser, Session
from app.core.responses import Result
from app.models import ChatTurn, Generation, User
from app.schemas import Page, RunCreate, RunView, VersionView
from app.services.apps import find_owned
from app.services.workflow_runs import TERMINAL, Run, control, create, get_run, owned
from app.workflows.worker import stream_key

router = APIRouter(prefix="/apps/{app_id}/runs", tags=["应用工作流"])


@router.post("", status_code=202)
async def submit(
    app_id: int, body: RunCreate, request: Request, user: CurrentUser, session: Session
) -> Result[RunView]:
    uid, version = user.id, user.token_version
    await session.close()
    row = await create(request.app.state, uid, app_id, version, body)
    return Result(data=RunView.model_validate(row))


@router.get("")
async def history(
    app_id: int,
    user: CurrentUser,
    session: Session,
    response: Response,
    page: Annotated[int, Query(ge=1, le=1000000)] = 1,
    size: Annotated[int, Query(ge=1, le=50)] = 20,
) -> Result[Page[RunView]]:
    await find_owned(session, user.id, app_id)
    response.headers["Cache-Control"] = "no-store"
    q = owned(user.id, app_id)
    rows = await session.scalars(
        q.order_by(Run.active_app_id.is_not(None).desc(), Run.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    total = await session.scalar(q.with_only_columns(func.count(Run.id)))
    return Result(
        data=Page[RunView](items=[RunView.model_validate(r) for r in rows], total=total)
    )


@router.get("/current")
async def current(
    app_id: int, user: CurrentUser, session: Session, response: Response
) -> Result[RunView | None]:
    await find_owned(session, user.id, app_id)
    response.headers["Cache-Control"] = "no-store"
    row = await session.scalar(
        owned(user.id, app_id).where(Run.active_app_id == app_id)
    )
    return Result(data=RunView.model_validate(row) if row else None)


@router.get("/{rid}")
async def detail(
    app_id: int, rid: str, user: CurrentUser, session: Session, response: Response
) -> Result[RunView]:
    await find_owned(session, user.id, app_id)
    response.headers["Cache-Control"] = "no-store"
    return Result(
        data=RunView.model_validate(await get_run(session, user.id, app_id, rid))
    )


@router.post("/{rid}/{action}")
async def change(
    app_id: int,
    rid: str,
    action: Literal["pause", "resume", "retry", "cancel"],
    request: Request,
    user: CurrentUser,
    session: Session,
) -> Result[RunView]:
    row = await control(request.app.state, session, user.id, app_id, rid, action)
    return Result(data=RunView.model_validate(row))


async def terminal(db, row, legacy):
    if legacy:
        if row.status != "COMPLETED":
            return JSONServerSentEvent(
                event="error",
                data={"message": row.error_message or "任务已停止", "code": 40900},
            )
        if row.result_version_id:
            version = await db.get(Generation, row.result_version_id)
            data = {
                "version": VersionView.model_validate(version).model_dump(
                    mode="json", by_alias=True
                )
            }
        else:
            data = {
                "version": None,
                "answer": (await db.get(ChatTurn, row.result_turn_id)).answer,
            }
        return JSONServerSentEvent(event="done", data=data)
    return JSONServerSentEvent(
        event="run_finished",
        data=RunView.model_validate(row).model_dump(mode="json", by_alias=True),
    )


def subscribe(state, row, token_version, cursor="0-0", legacy=False):
    async def events():
        last = cursor
        if legacy:
            yield JSONServerSentEvent(
                event="start",
                data={"mode": row.generation_type, "baseVersion": row.base_version_id},
            )
        try:
            while True:
                async with state.sessions() as db:
                    await find_owned(db, row.user_id, row.app_id)
                    user = await db.get(User, row.user_id)
                    if not user.is_active or user.token_version != token_version:
                        raise HTTPException(401, "登录已失效")
                    active = await get_run(db, row.user_id, row.app_id, row.run_id)
                    end = active.status in TERMINAL or active.status == "PAUSED"
                    final = await terminal(db, active, legacy) if end else None
                batch = await state.pool.redis.xread(
                    {stream_key(row): last}, count=256, block=None if end else 800
                )
                if not batch and end:
                    yield final
                    return
                for _, items in batch:
                    for key, fields in items:
                        last = key.decode()
                        data = json.loads(fields[b"data"])
                        kind = data.pop("event")
                        if legacy:
                            if (
                                kind == "token"
                                and data.get("node") != "prompt_enhancer"
                            ):
                                kind = "answer_delta"
                            elif not kind.startswith(("file_", "tool_")):
                                continue
                        yield JSONServerSentEvent(event=kind, id=last, data=data)
        except RedisError:
            if end:
                yield final
            else:
                yield JSONServerSentEvent(
                    event="error", data={"message": "事件流暂不可用"}
                )
        except HTTPException as exc:
            yield JSONServerSentEvent(event="error", data={"message": exc.detail})

    return EventSourceResponse(
        events(), ping=15, send_timeout=15, headers={"Cache-Control": "no-store"}
    )


@router.get(
    "/{rid}/events",
    response_class=EventSourceResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def watch(
    app_id: int,
    rid: str,
    request: Request,
    user: CurrentUser,
    session: Session,
    after: Annotated[str, Query(pattern=r"^\d{1,19}-\d{1,19}$")] = "0-0",
    last_event_id: Annotated[str | None, Header(pattern=r"^\d{1,19}-\d{1,19}$")] = None,
):
    await find_owned(session, user.id, app_id)
    row = await get_run(session, user.id, app_id, rid)
    if not request.app.state.pool:
        raise HTTPException(503, "工作流服务未启动")
    version = user.token_version
    await session.close()
    return subscribe(request.app.state, row, version, last_event_id or after)
