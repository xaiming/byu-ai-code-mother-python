from contextlib import aclosing

from fastapi import APIRouter, HTTPException, Request, Response
from sse_starlette import EventSourceResponse, JSONServerSentEvent

from app.core.auth import CurrentUser, Session
from app.core.responses import Result
from app.workflows.runner import run_workflow
from app.workflows.state import Services, WorkflowRequest, initial_state

router = APIRouter(prefix="/workflow", tags=["独立工作流"])


async def prepare(body: WorkflowRequest, request: Request, user_id: int, session):
    app = request.app.state
    if app.codegen_model is None or app.chat_model is None:
        raise HTTPException(503, "后端尚未配置 DEEPSEEK_API_KEY")
    await session.close()
    return run_workflow(
        initial_state(body, user_id),
        Services(app.settings, app.chat_model, app.codegen_model),
    )


@router.post("/execute")
async def execute(
    body: WorkflowRequest,
    request: Request,
    response: Response,
    user: CurrentUser,
    session: Session,
) -> Result[dict]:
    response.headers["Cache-Control"] = "no-store"
    async with aclosing(await prepare(body, request, user.id, session)) as events:
        async for event in events:
            if event["event"] == "workflow_error":
                raise HTTPException(event["status_code"], event["message"])
            if event["event"] == "workflow_completed":
                return Result(data=event)
    raise HTTPException(502, "未收到工作流结果")


@router.post(
    "/execute-sse",
    response_class=EventSourceResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def stream(
    body: WorkflowRequest, request: Request, user: CurrentUser, session: Session
) -> EventSourceResponse:
    output = await prepare(body, request, user.id, session)

    async def frames():
        async with aclosing(output) as events:
            async for item in events:
                yield JSONServerSentEvent(event=item.pop("event"), data=item)

    return EventSourceResponse(
        frames(), ping=15, send_timeout=15, headers={"Cache-Control": "no-store"}
    )
