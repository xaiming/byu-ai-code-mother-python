import logging
from contextlib import aclosing
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sse_starlette import EventSourceResponse, JSONServerSentEvent

from app.ai.memory import Conversation
from app.core.auth import CurrentUser, Session
from app.core.responses import Result
from app.schemas import ChatInput, HistoryView, TurnView
from app.services.apps import find_owned
from app.services.chat import Chat

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/apps/{app_id}/chat", tags=["应用对话"])


@router.get("/history")
async def history(
    app_id: int,
    request: Request,
    response: Response,
    user: CurrentUser,
    session: Session,
    before: Annotated[int | None, Query(gt=0)] = None,
    size: Annotated[int, Query(ge=1, le=50)] = 20,
) -> Result[HistoryView]:
    await find_owned(session, user.id, app_id)
    settings = request.app.state.settings
    rows = await Conversation(user.id, app_id).recent(session, size + 1, before)
    response.headers["Cache-Control"] = "no-store"
    return Result(
        data=HistoryView(
            items=rows[-size:],
            next_before=rows[-size].id if len(rows) > size else None,
            model=settings.deepseek_model,
            configured=request.app.state.chat_model is not None,
        )
    )


async def get_chat(
    app_id: int, user: CurrentUser, session: Session, request: Request
) -> Chat:
    app = await find_owned(session, user.id, app_id)
    state = request.app.state
    if state.chat_model is None:
        raise HTTPException(503, "后端尚未配置 DEEPSEEK_API_KEY")
    chat = Chat(
        Conversation(user.id, app_id),
        user.token_version,
        app.init_prompt,
        state.settings,
        state.sessions,
        state.redis,
        state.chat_model,
    )
    # Do not keep the authentication transaction open during model inference.
    await session.close()
    return chat


ChatDependency = Annotated[Chat, Depends(get_chat)]


@router.post("")
async def reply(
    body: ChatInput, chat: ChatDependency, response: Response
) -> Result[TurnView]:
    response.headers["Cache-Control"] = "no-store"
    async with aclosing(chat.run(body.message, stream=False)) as turns:
        return Result(data=await anext(turns))


@router.post(
    "/stream",
    response_class=EventSourceResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def stream(body: ChatInput, chat: ChatDependency) -> EventSourceResponse:
    async def events():
        yield JSONServerSentEvent(
            event="start", data={"model": chat.settings.deepseek_model}
        )
        try:
            async with aclosing(chat.run(body.message, stream=True)) as output:
                async for part in output:
                    if isinstance(part, str):
                        yield JSONServerSentEvent(event="token", data={"text": part})
                    else:
                        yield JSONServerSentEvent(
                            event="done",
                            data=part.model_dump(mode="json", by_alias=True),
                        )
        except HTTPException as exc:
            yield JSONServerSentEvent(
                event="error",
                data={"code": exc.status_code * 100, "message": exc.detail},
            )
        except Exception as exc:
            logger.error("Stream failed (%s)", type(exc).__name__)
            yield JSONServerSentEvent(
                event="error",
                data={"code": 50000, "message": "对话异常，请刷新历史后重试"},
            )

    return EventSourceResponse(
        events(), ping=15, send_timeout=15, headers={"Cache-Control": "no-store"}
    )
